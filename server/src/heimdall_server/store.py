"""The server's InfluxDB store: writes each accepted reading, reject, node
state, and operator reset, and the drone's states and altitudes, as
docs/data-schema.md (InfluxDB) lays them out, and reads back where a node
left off, so a restarted server does not reopen replays.

Every call goes to InfluxDB at once and raises StoreError when it fails, so a
reading is never dropped without a word; what to do then is the caller's call.
"""

import math
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.flux_table import FluxRecord
from influxdb_client.client.write_api import SYNCHRONOUS
from influxdb_client.rest import ApiException

from heimdall_server.altitude import Altitude, DroneState
from heimdall_server.position_queries import (
    FAR_FUTURE,
    LATEST_DROP_FLUX,
    LATEST_RESET_FLUX,
    NEWEST_READING_FLUX,
)
from heimdall_server.settings import InfluxSettings

# How long one InfluxDB call may take before it counts as failed, in milliseconds.
TIMEOUT_MS = 10_000

# A node id as docs/data-schema.md (Conventions) allows it.
NODE_ID = re.compile(r"[a-z0-9-]{1,32}")

# Where UTC milliseconds count from, for exact conversions to and from datetimes.
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
ONE_MS = timedelta(milliseconds=1)

# A reading's fields by the kind docs/data-schema.md (Reading) gives them.
TEXT_FIELDS = ("node", "jws")
INTEGER_FIELDS = ("boot", "seq", "ts", "up_ms")
DECIMAL_FIELDS = ("p_hpa", "temp_c", "tilt_deg")
FLAG_FIELDS = ("armed", "tamper")


class StoreError(RuntimeError):
    """InfluxDB could not be reached, or refused a write or a query. The message
    says what was being written or read and where InfluxDB was, and never holds the token."""


@dataclass(frozen=True)
class Reading:
    """One reading the server accepted: its body's fields (docs/data-schema.md,
    Reading), ts in UTC milliseconds, and jws, the whole signed message it came
    in, so it can be checked again later. jws is left out of repr to keep log lines short."""

    node: str
    boot: int
    seq: int
    ts: int
    up_ms: int
    p_hpa: float
    temp_c: float
    tilt_deg: float | None
    armed: bool
    tamper: bool
    jws: str = field(repr=False)

    def __post_init__(self) -> None:
        """Refuses, by field name, a value the schema does not allow, so no
        reading is ever stored with a field quietly changed: InfluxDB skips a NaN
        or infinite field without a word, and a cast would turn "false" into True
        and 3.7 into 3. A whole number is a fine decimal; true and false are not numbers."""
        for name in TEXT_FIELDS + INTEGER_FIELDS + DECIMAL_FIELDS + FLAG_FIELDS:
            value = getattr(self, name)
            wanted = wanted_kind(name, value)
            if wanted:
                raise ValueError(f"{name} must be {wanted}, not {value!r}")


@dataclass(frozen=True)
class NodePosition:
    """Where a node left off: its last accepted (boot, seq) since its latest
    reset, or None when it has none; that reset's time in UTC milliseconds, or
    None when it was never reset; the reading that (boot, seq) came in, or
    None; and when its newest drop that counts toward rejecting was, in UTC
    milliseconds by the server clock, or None when it never had one."""

    last: tuple[int, int] | None
    reset_ms: int | None
    newest: Reading | None = None
    last_drop_ms: int | None = None


def wanted_kind(name: str, value: object) -> str | None:
    """What kind of value the reading field must hold, when value is not of
    it, or None when it is. Only tilt_deg may be None, for an unarmed node."""
    is_number = isinstance(value, int | float) and not isinstance(value, bool)
    if name in TEXT_FIELDS:
        return None if isinstance(value, str) else "a string"
    if name in INTEGER_FIELDS:
        return None if is_number and isinstance(value, int) else "an integer"
    if name in FLAG_FIELDS:
        return None if isinstance(value, bool) else "true or false"
    if name == "tilt_deg" and value is None:
        return None
    return None if is_number and is_finite(value) else "a finite number"


def is_finite(value: int | float) -> bool:
    """True when value is a number a float can hold exactly enough to store:
    not NaN or infinite, and not a whole number too large for a float, which
    JSON allows and math.isfinite would raise OverflowError on."""
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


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
        at = now_ms()
        point = Point("node_reset").tag("node", node).field("reason", reason)
        self._write(point.time(at, WritePrecision.MS), f"node_reset {node}")
        return at

    def position(self, node: str) -> NodePosition:
        """Reads back where the node left off: its latest reset, then its
        reading with the highest (boot, seq) from that reset on, or from the
        start when it was never reset, and its newest counted drop since then."""
        quoted = {
            "bucket": flux_string(self._settings.bucket),
            "node": flux_string(node),
            "far_future": FAR_FUTURE,
        }
        reset = self._query(LATEST_RESET_FLUX.format(**quoted), f"node_reset {node}")
        reset_ms = time_ms(reset[0]) if reset else None
        start = (EPOCH + (reset_ms or 0) * ONE_MS).isoformat()
        flux = NEWEST_READING_FLUX.format(start=flux_string(start), **quoted)
        newest = self._query(flux, f"the last node_reading of {node}")
        flux = LATEST_DROP_FLUX.format(start=flux_string(start), **quoted)
        drop = self._query(flux, f"the newest node_reject of {node}")
        reading = stored_reading(node, newest[0]) if newest else None
        return NodePosition(
            last=(reading.boot, reading.seq) if reading else None,
            reset_ms=reset_ms,
            newest=reading,
            last_drop_ms=time_ms(drop[0]) if drop else None,
        )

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
