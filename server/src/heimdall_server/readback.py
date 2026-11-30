"""How the store reads a node back from InfluxDB, so a restarted server goes on
where it left off: no replay reopens, and the node's state, held tamper
included, is what it was (docs/data-schema.md, Server checks and Node state).

It runs the Flux in position_queries.py through the store's own query call, so
every failure is the store's StoreError, naming what was being read.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from influxdb_client.client.flux_table import FluxRecord

from heimdall_server.errors import StoreError
from heimdall_server.position_queries import (
    FAR_FUTURE,
    FIRST_TAMPER_FLUX,
    LATEST_DROP_FLUX,
    LATEST_POSITION_FLUX,
    LATEST_RESET_FLUX,
    LATEST_TAMPER_CLEAR_FLUX,
    READING_AT_FLUX,
)
from heimdall_server.reading_fields import DECIMAL_FIELDS, FLAG_FIELDS, INTEGER_FIELDS, Reading

# Where UTC milliseconds count from, for exact conversions to and from datetimes.
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
ONE_MS = timedelta(milliseconds=1)

# Runs one Flux query and returns its records; the str says what it reads, for its StoreError.
Query = Callable[[str, str], list]


@dataclass(frozen=True)
class NodePosition:
    """Where a node left off: its last accepted (boot, seq) since its latest
    reset, or None when it has none; that reset's time in UTC milliseconds, or
    None when it was never reset; the reading that (boot, seq) came in, or
    None; when its newest drop that counts toward rejecting was, in UTC
    milliseconds by the server clock, or None when it never had one; when an
    operator last cleared its tamper, or None; and the ts of its first reading
    that said tamper since then, which holds it tamper (ADR 0006), or None."""

    last: tuple[int, int] | None
    reset_ms: int | None
    newest: Reading | None = None
    last_drop_ms: int | None = None
    tamper_cleared_ms: int | None = None
    tamper_since_ms: int | None = None


def time_ms(record: FluxRecord) -> int:
    """A record's time in UTC milliseconds, the nanoseconds below it dropped,
    so a reading's comes back as its ts (store.reading_time_ns)."""
    return (record.get_time() - EPOCH) // ONE_MS


def iso(at_ms: int) -> str:
    """A time in UTC milliseconds as an ISO 8601 string, as Flux's time() takes it."""
    return (EPOCH + at_ms * ONE_MS).isoformat()


def stored_reading(node: str, record: FluxRecord) -> Reading:
    """The reading in one node_reading record with its fields side by side,
    as write_reading stored it, ts from its time. A missing field reads as
    None, which Reading refuses by name, except tilt_deg, left out when null."""
    names = INTEGER_FIELDS + DECIMAL_FIELDS + FLAG_FIELDS + ("jws",)
    fields = {name: record.values.get(name) for name in names}
    return Reading(node=node, **(fields | {"ts": time_ms(record)}))


def flux_string(value: str) -> str:
    """The value as a Flux string literal: in double quotes, with backslashes,
    quotes, and ${ escaped, so no value can end the string or run as Flux."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("${", "\\${")
    return f'"{escaped}"'


class ReadBack:
    """Reads each node back from one bucket, through the store's query call."""

    def __init__(self, query: Query, bucket: str) -> None:
        """Reads from the bucket with query, the store's own query call."""
        self._query = query
        self._bucket = flux_string(bucket)

    def position(self, node: str) -> NodePosition:
        """Reads back where the node left off: its latest reset, then its
        reading with the highest (boot, seq) from that reset on, or from the
        start when it was never reset, its newest counted drop since then, and
        its held tamper."""
        quoted = self._quoted(node)
        reset = self._query(LATEST_RESET_FLUX.format(**quoted), f"node_reset {node}")
        reset_ms = time_ms(reset[0]) if reset else None
        start = flux_string(iso(reset_ms or 0))
        reading = self._newest_reading(node, start, quoted)
        flux = LATEST_DROP_FLUX.format(start=start, **quoted)
        drop = self._query(flux, f"the newest node_reject of {node}")
        cleared_ms = self.latest_tamper_clear(node)
        return NodePosition(
            last=(reading.boot, reading.seq) if reading else None,
            reset_ms=reset_ms,
            newest=reading,
            last_drop_ms=time_ms(drop[0]) if drop else None,
            tamper_cleared_ms=cleared_ms,
            tamper_since_ms=self.first_tamper_since(node, cleared_ms or 0),
        )

    def _quoted(self, node: str) -> dict[str, str]:
        """What every query takes, each as Flux: the bucket, the node, and where reads stop."""
        return {"bucket": self._bucket, "node": flux_string(node), "far_future": FAR_FUTURE}

    def latest_tamper_clear(self, node: str) -> int | None:
        """When an operator last cleared the node's tamper, in UTC
        milliseconds by the server clock, or None when never (ADR 0006)."""
        flux = LATEST_TAMPER_CLEAR_FLUX.format(**self._quoted(node))
        clear = self._query(flux, f"tamper clear of {node}")
        return time_ms(clear[0]) if clear else None

    def first_tamper_since(self, node: str, start_ms: int) -> int | None:
        """The ts of the node's first reading that said tamper at or after
        start_ms, which holds it tamper (ADR 0006), or None when there is none."""
        flux = FIRST_TAMPER_FLUX.format(start=flux_string(iso(start_ms)), **self._quoted(node))
        tamper = self._query(flux, f"the first tamper reading of {node}")
        return time_ms(tamper[0]) if tamper else None

    def _newest_reading(self, node: str, start: str, quoted: dict[str, str]) -> Reading | None:
        """The node's reading with the highest (boot, seq) from start on, or
        None when it has none: its time, boot, and seq first, then that one
        reading whole from its millisecond, so only boot and seq of the others
        are read. A stored reading the server cannot read back raises
        StoreError naming the node, which the callers retry, as for InfluxDB
        being down, rather than a ValueError that would stop the server."""
        flux = LATEST_POSITION_FLUX.format(start=start, **quoted)
        top = self._query(flux, f"the last node_reading of {node}")
        if not top:
            return None
        boot, seq, at_ms = top[0].values.get("boot"), top[0].values.get("seq"), time_ms(top[0])
        what = f"the node_reading of {node} at {iso(at_ms)}"
        if not isinstance(boot, int) or not isinstance(seq, int):
            raise StoreError(f"could not read back {what}: boot {boot!r} and seq {seq!r}")
        span = {"start": flux_string(iso(at_ms)), "stop": flux_string(iso(at_ms + 1))}
        found = self._query(READING_AT_FLUX.format(boot=boot, seq=seq, **span, **quoted), what)
        if not found:
            raise StoreError(f"could not read back {what}: boot {boot} seq {seq} is gone")
        try:
            return stored_reading(node, found[0])
        except ValueError as error:
            raise StoreError(f"could not read back {what}: {error}") from error
