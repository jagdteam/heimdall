"""The server's InfluxDB store: writes each accepted reading, reject, node
state, operator reset, and tamper clear, and the drone's states and altitudes, as
docs/data-schema.md (InfluxDB) lays them out, and reads back where a node
left off, so a restarted server does not reopen replays.

Every call goes to InfluxDB at once and raises StoreError when it fails, so a
reading is never dropped without a word; what to do then is the caller's call.
"""

import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.flux_table import FluxRecord
from influxdb_client.client.write_api import SYNCHRONOUS
from influxdb_client.rest import ApiException

from heimdall_server.altitude import Altitude, DroneState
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

# Still importable from here, where it lived before reading_fields.py, for the
# code that imports it from the store.
from heimdall_server.reading_fields import is_finite as is_finite
from heimdall_server.settings import InfluxSettings

# How long one InfluxDB call may take before it counts as failed, in milliseconds.
TIMEOUT_MS = 10_000

# A node id as docs/data-schema.md (Conventions) allows it.
NODE_ID = re.compile(r"[a-z0-9-]{1,32}")

# Where UTC milliseconds count from, for exact conversions to and from datetimes.
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
ONE_MS = timedelta(milliseconds=1)


class StoreError(RuntimeError):
    """InfluxDB could not be reached, or refused a write or a query. The message
    says what was being written or read and where InfluxDB was, and never holds the token."""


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


def reading_time_ns(reading: Reading) -> int:
    """The time a reading is stored at, in UTC nanoseconds: its ts in ms, plus
    its seq in the nanoseconds below that ms. InfluxDB keeps one point per
    node and time, so two readings with the same ts, as after the node's clock
    steps back, would otherwise leave only the second. Anything read at ms
    precision still sees ts (docs/data-schema.md, InfluxDB)."""
    return reading.ts * 1_000_000 + reading.seq % 1_000_000


def time_ms(record: FluxRecord) -> int:
    """A record's time in UTC milliseconds, the nanoseconds below it dropped,
    so a reading's comes back as its ts (reading_time_ns)."""
    return (record.get_time() - EPOCH) // ONE_MS


def stored_reading(node: str, record: FluxRecord) -> Reading:
    """The reading in one node_reading record with its fields side by side,
    as write_reading stored it, ts from its time. A missing field reads as
    None, which Reading refuses by name, except tilt_deg, left out when null."""
    names = INTEGER_FIELDS + DECIMAL_FIELDS + FLAG_FIELDS + ("jws",)
    fields = {name: record.values.get(name) for name in names}
    return Reading(node=node, **(fields | {"ts": time_ms(record)}))


def now_ms() -> int:
    """The time now in UTC milliseconds since the epoch."""
    return time.time_ns() // 1_000_000


def flux_string(value: str) -> str:
    """The value as a Flux string literal: in double quotes, with backslashes,
    quotes, and ${ escaped, so no value can end the string or run as Flux."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("${", "\\${")
    return f'"{escaped}"'


def describe(error: Exception) -> str:
    """A short account of an InfluxDB failure: the HTTP status and InfluxDB's
    own message when it answered, or the connection error when it did not."""
    if isinstance(error, ApiException):
        return f"HTTP {error.status} {error.reason}: {error.message or error.body or ''}".strip()
    return f"{type(error).__name__}: {error}"


class Store:
    """The server's connection to InfluxDB, with the server's own token, which
    can read and write the bucket and nothing else (infra/README.md)."""

    def __init__(self, settings: InfluxSettings) -> None:
        """Prepares the connection; nothing is sent until the first call."""
        self._settings = settings
        self._client = InfluxDBClient(
            url=settings.url, token=settings.token, org=settings.org, timeout=TIMEOUT_MS
        )
        # SYNCHRONOUS: each write is sent before it returns, never batched for
        # later, so a failure raises here, with the reading it was for.
        self._write_api = self._client.write_api(write_options=SYNCHRONOUS)
        self._query_api = self._client.query_api()

    def __enter__(self) -> "Store":
        """Returns the store, for use in a with block that closes it."""
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Closes the store at the end of a with block."""
        self.close()

    def close(self) -> None:
        """Closes the connection to InfluxDB."""
        self._client.close()

    def write_reading(self, reading: Reading) -> None:
        """Writes one accepted reading as a node_reading point at its ts, plus
        the reading_time_ns tie-break below the millisecond. The
        decimals are written as floats even when whole, as JSON may send 1010,
        so a field never changes type and gets refused. A null tilt_deg is left
        out. Reading has already refused any value of the wrong kind."""
        point = (
            Point("node_reading")
            .tag("node", reading.node)
            .field("p_hpa", float(reading.p_hpa))
            .field("temp_c", float(reading.temp_c))
            .field("armed", reading.armed)
            .field("tamper", reading.tamper)
            .field("boot", reading.boot)
            .field("seq", reading.seq)
            .field("up_ms", reading.up_ms)
            .field("jws", reading.jws)
            .time(reading_time_ns(reading), WritePrecision.NS)
        )
        if reading.tilt_deg is not None:
            point.field("tilt_deg", float(reading.tilt_deg))
        self._write(point, f"node_reading {reading.node} boot {reading.boot} seq {reading.seq}")

    def write_reject(self, node: str, reason: str) -> None:
        """Writes a node_reject point for one dropped message, tagged with the
        node ("unknown" when its id has no key) and the reason, with count 1.
        It is timed now to the nanosecond, so two drops in the same millisecond
        stay two points and the count stays right."""
        point = Point("node_reject").tag("node", node).tag("reason", reason).field("count", 1)
        self._write(point.time(time.time_ns(), WritePrecision.NS), f"node_reject {node} {reason}")

    def write_state(self, node: str, state: str, age_s: float | None) -> None:
        """Writes a node_state point now: the node's state and the age of its
        newest accepted reading, in seconds, always as a float. age_s is None,
        and left out as a null tilt_deg is, before the node's first reading."""
        point = Point("node_state").tag("node", node).field("state", state)
        if age_s is not None:
            point.field("age_s", float(age_s))
        self._write(point.time(now_ms(), WritePrecision.MS), f"node_state {node}")

    def write_drone_state(self, state: DroneState) -> None:
        """Writes one drone state as a drone_state point at its ts. baro_m is
        written as a float even when whole, so the field never changes type."""
        point = Point("drone_state").tag("drone", state.drone).field("baro_m", float(state.baro_m))
        for name in ("h_cm", "tof_cm", "bat_pct", "motor_s"):
            point.field(name, getattr(state, name))
        point.time(state.ts, WritePrecision.MS)
        self._write(point, f"drone_state {state.drone} at {state.ts}")

    def write_drone_altitude(self, drone: str, ts: int, altitude: Altitude) -> None:
        """Writes one drone altitude as a drone_altitude point at ts, its
        heights as floats and corrected and ceiling_alert as true or false."""
        point = Point("drone_altitude").tag("drone", drone).field("alt_m", float(altitude.alt_m))
        point.field("corrected", bool(altitude.corrected))
        point.field("ceiling_margin_m", float(altitude.ceiling_margin_m))
        point.field("ceiling_alert", bool(altitude.ceiling_alert))
        self._write(point.time(ts, WritePrecision.MS), f"drone_altitude {drone} at {ts}")

    def write_reset(self, node: str, reason: str) -> int:
        """Writes a node_reset point for the node, with the operator's reason,
        at the time now, and returns that time in UTC milliseconds."""
        return self._write_operator_record("node_reset", node, reason)

    def write_tamper_clear(self, node: str, reason: str) -> int:
        """Writes a node_tamper_clear point for the node, with the operator's
        reason, at the time now, ending its held tamper (ADR 0006), and returns
        that time in UTC milliseconds."""
        return self._write_operator_record("node_tamper_clear", node, reason)

    def _write_operator_record(self, measurement: str, node: str, reason: str) -> int:
        """Writes one operator's record for the node, with its reason, at the
        time now, and returns that time in UTC milliseconds."""
        at = now_ms()
        point = Point(measurement).tag("node", node).field("reason", reason)
        self._write(point.time(at, WritePrecision.MS), f"{measurement} {node}")
        return at

    def position(self, node: str) -> NodePosition:
        """Reads back where the node left off: its latest reset, then its
        reading with the highest (boot, seq) from that reset on, or from the
        start when it was never reset, its newest counted drop since then, and
        its held tamper."""
        quoted = {
            "bucket": flux_string(self._settings.bucket),
            "node": flux_string(node),
            "far_future": FAR_FUTURE,
        }
        reset = self._query(LATEST_RESET_FLUX.format(**quoted), f"node_reset {node}")
        reset_ms = time_ms(reset[0]) if reset else None
        start = (EPOCH + (reset_ms or 0) * ONE_MS).isoformat()
        reading = self._newest_reading(node, start, quoted)
        flux = LATEST_DROP_FLUX.format(start=flux_string(start), **quoted)
        drop = self._query(flux, f"the newest node_reject of {node}")
        cleared_ms, since_ms = self._tamper_hold(node, quoted)
        return NodePosition(
            last=(reading.boot, reading.seq) if reading else None,
            reset_ms=reset_ms,
            newest=reading,
            last_drop_ms=time_ms(drop[0]) if drop else None,
            tamper_cleared_ms=cleared_ms,
            tamper_since_ms=since_ms,
        )

    def _tamper_hold(self, node: str, quoted: dict[str, str]) -> tuple[int | None, int | None]:
        """Reads back when the node's tamper was last cleared, and the ts of
        its first reading that said tamper from then on, or from the start
        when it was never cleared (ADR 0006). Either is None when there is none."""
        clear = self._query(LATEST_TAMPER_CLEAR_FLUX.format(**quoted), f"tamper clear of {node}")
        cleared_ms = time_ms(clear[0]) if clear else None
        start = (EPOCH + (cleared_ms or 0) * ONE_MS).isoformat()
        flux = FIRST_TAMPER_FLUX.format(start=flux_string(start), **quoted)
        tamper = self._query(flux, f"the first tamper reading of {node}")
        return cleared_ms, time_ms(tamper[0]) if tamper else None

    def _newest_reading(self, node: str, start: str, quoted: dict) -> Reading | None:
        """The node's reading with the highest (boot, seq) from start on, or
        None when it has none: its time, boot, and seq first, then that one
        reading whole from its millisecond, so only boot and seq of the others
        are read. A stored reading the server cannot read back raises
        StoreError naming the node, which the callers retry, as for InfluxDB
        being down, rather than a ValueError that would stop the server."""
        flux = LATEST_POSITION_FLUX.format(start=flux_string(start), **quoted)
        top = self._query(flux, f"the last node_reading of {node}")
        if not top:
            return None
        boot, seq, at_ms = top[0].values.get("boot"), top[0].values.get("seq"), time_ms(top[0])
        at = EPOCH + at_ms * ONE_MS
        what = f"the node_reading of {node} at {at.isoformat()}"
        if not isinstance(boot, int) or not isinstance(seq, int):
            raise StoreError(f"could not read back {what}: boot {boot!r} and seq {seq!r}")
        span = {"start": at.isoformat(), "stop": (at + ONE_MS).isoformat()}
        span = {name: flux_string(value) for name, value in span.items()}
        flux = READING_AT_FLUX.format(boot=boot, seq=seq, **span, **quoted)
        found = self._query(flux, what)
        if not found:
            raise StoreError(f"could not read back {what}: boot {boot} seq {seq} is gone")
        try:
            return stored_reading(node, found[0])
        except ValueError as error:
            raise StoreError(f"could not read back {what}: {error}") from error

    def _write(self, point: Point, what: str) -> None:
        """Sends one point to the bucket, raising StoreError that names what it was for."""
        try:
            self._write_api.write(bucket=self._settings.bucket, record=point)
        except Exception as error:
            raise StoreError(
                f"could not write {what} to InfluxDB at {self._settings.url}: {describe(error)}"
            ) from error

    def _query(self, flux: str, what: str) -> list:
        """Runs one Flux query and returns its records, raising StoreError that
        names what it was reading."""
        try:
            tables = self._query_api.query(flux)
        except Exception as error:
            raise StoreError(
                f"could not read {what} from InfluxDB at {self._settings.url}: {describe(error)}"
            ) from error
        return [record for table in tables for record in table.records]
