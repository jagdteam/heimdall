"""The server's InfluxDB store: writes each accepted reading, reject, node
state, operator reset, and tamper clear, and the drone's states and altitudes, as
docs/data-schema.md (InfluxDB) lays them out, and reads back where a node
left off (readback.py), so a restarted server does not reopen replays.

Every call goes to InfluxDB at once and raises StoreError when it fails, so a
reading is never dropped without a word; what to do then is the caller's call.
"""

import re
import time

from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS
from influxdb_client.rest import ApiException

from heimdall_server.altitude import Altitude, DroneState
from heimdall_server.errors import StoreError

# Still importable from here, where they lived before, for the code that
# imports them from the store: reading_fields.py has the reading's fields,
# position_queries.py the read-back's Flux, and readback.py the read-back.
from heimdall_server.position_queries import FAR_FUTURE as FAR_FUTURE
from heimdall_server.readback import EPOCH as EPOCH
from heimdall_server.readback import ONE_MS as ONE_MS
from heimdall_server.readback import NodePosition, ReadBack
from heimdall_server.readback import flux_string as flux_string
from heimdall_server.reading_fields import Reading
from heimdall_server.reading_fields import is_finite as is_finite
from heimdall_server.settings import InfluxSettings

# How long one InfluxDB call may take before it counts as failed, in milliseconds.
TIMEOUT_MS = 10_000

# A node id as docs/data-schema.md (Conventions) allows it.
NODE_ID = re.compile(r"[a-z0-9-]{1,32}")


def reading_time_ns(reading: Reading) -> int:
    """The time a reading is stored at, in UTC nanoseconds: its ts in ms, plus
    its seq in the nanoseconds below that ms. InfluxDB keeps one point per
    node and time, so two readings with the same ts, as after the node's clock
    steps back, would otherwise leave only the second. Anything read at ms
    precision still sees ts (docs/data-schema.md, InfluxDB)."""
    return reading.ts * 1_000_000 + reading.seq % 1_000_000


def now_ms() -> int:
    """The time now in UTC milliseconds since the epoch."""
    return time.time_ns() // 1_000_000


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
        self._read_back = ReadBack(self._query, settings.bucket)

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

    def write_tamper_clear(self, node: str, reason: str, by: str) -> int:
        """Writes a node_tamper_clear point for the node, with the operator's
        reason and login, at the time now, ending its held tamper (ADR 0006),
        and returns that time in UTC milliseconds."""
        return self._write_operator_record("node_tamper_clear", node, reason, by=by)

    def _write_operator_record(self, measurement: str, node: str, reason: str, **more) -> int:
        """Writes one operator's record for the node, with its reason and any
        more text fields, at the time now, and returns that time in UTC milliseconds."""
        at = now_ms()
        point = Point(measurement).tag("node", node).field("reason", reason)
        for name, value in more.items():
            point.field(name, value)
        self._write(point.time(at, WritePrecision.MS), f"{measurement} {node}")
        return at

    def position(self, node: str) -> NodePosition:
        """Reads back where the node left off (readback.ReadBack.position)."""
        return self._read_back.position(node)

    def latest_tamper_clear(self, node: str) -> int | None:
        """When the node's tamper was last cleared (readback.ReadBack.latest_tamper_clear)."""
        return self._read_back.latest_tamper_clear(node)

    def first_tamper_since(self, node: str, start_ms: int) -> int | None:
        """The ts of the node's first tamper reading from start_ms on
        (readback.ReadBack.first_tamper_since)."""
        return self._read_back.first_tamper_since(node, start_ms)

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
