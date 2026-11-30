"""The server's checks on each live drone state (docs/data-schema.md, Drone
state): the reading checks, in the same order, with the drone's two changes.
Drone state is live only, so bad_time is a ts more than 5 s from the server
clock either way, and replay is a ts not newer than the last accepted one.
There are no buffered drone states, so there is no duplicate check.

check() only decides; accepted() is called by the caller once it has used
an accepted state, as with readings (checks.py).
"""

import re
import threading
from dataclasses import dataclass

from heimdall_server import jws
from heimdall_server.altitude import DroneState
from heimdall_server.checks import (
    LARGEST_INTEGER,
    UNKNOWN_NODE,
    BodyError,
    NodeKeys,
    Reason,
    json_object,
)
from heimdall_server.store import NODE_ID, is_finite
from heimdall_server.text import printable

# Every drone's state topic; the middle level is the drone id.
STATE_TOPIC = re.compile(r"heimdall/v1/drone/([^/]*)/state")

# How far a drone state's ts may be from the server clock, either way, in ms.
MOST_OFF_MS = 5 * 1000

# The whole-number fields of a drone state, besides ts (docs/data-schema.md, Drone state).
INTEGER_FIELDS = ("h_cm", "tof_cm", "bat_pct", "motor_s")


@dataclass(frozen=True)
class DroneAccepted:
    """A drone state that passed every check."""

    state: DroneState


@dataclass(frozen=True)
class DroneRejected:
    """A dropped drone state: the drone it is counted against (unknown when
    the topic names no drone with a key), why, and a detail safe to print."""

    drone: str
    reason: Reason
    detail: str


class DroneChecker:
    """Runs the checks on each received drone state, against each drone's
    public key and the ts of its last accepted state."""

    def __init__(self, keys: NodeKeys) -> None:
        """Checks against the given keys, each named after its drone."""
        self._keys = keys
        self._last_ts: dict[str, int] = {}
        self._lock = threading.Lock()

    @property
    def drones(self) -> tuple[str, ...]:
        """The ids of every drone with a key."""
        return self._keys.nodes

    def check(self, topic: str, payload: bytes, now_ms: int) -> DroneAccepted | DroneRejected:
        """Runs the checks on one message, with the server clock at now_ms
        (UTC milliseconds), and returns the state or the first failure."""
        match = STATE_TOPIC.fullmatch(topic)
        drone = match.group(1) if match else ""
        key = self._keys.get(drone) if NODE_ID.fullmatch(drone) else None
        if key is None:
            shown = printable(drone.encode())
            return DroneRejected(UNKNOWN_NODE, Reason.UNKNOWN_ID, f"no public key for {shown!r}")
        try:
            parts = jws.split(payload)
        except jws.MalformedError as error:
            return DroneRejected(drone, Reason.MALFORMED, str(error))
        if not jws.verifies(key, parts):
            return DroneRejected(drone, Reason.BAD_SIGNATURE, "the signature does not verify")
        try:
            state = parse_drone_body(parts.body, drone)
        except BodyError as error:
            return DroneRejected(drone, Reason.BAD_BODY, str(error))
        return self._check_time(state, now_ms)

    def accepted(self, state: DroneState) -> None:
        """Records the state's ts as its drone's last accepted."""
        with self._lock:
            self._last_ts[state.drone] = state.ts

    def _check_time(self, state: DroneState, now_ms: int) -> DroneAccepted | DroneRejected:
        """The replay and bad_time checks on a signed, well-formed state."""
        with self._lock:
            last = self._last_ts.get(state.drone)
        if last is not None and state.ts <= last:
            detail = f"ts {state.ts} is not newer than the last accepted {last}"
            return DroneRejected(state.drone, Reason.REPLAY, detail)
        if abs(state.ts - now_ms) > MOST_OFF_MS:
            off_s = (state.ts - now_ms) / 1000
            detail = (
                f"ts {state.ts} is {off_s:+.1f} s from the server clock {now_ms}; "
                "the laptop's clock looks off; check its time sync"
            )
            return DroneRejected(state.drone, Reason.BAD_TIME, detail)
        return DroneAccepted(state)


def parse_drone_body(body: bytes, topic_drone: str) -> DroneState:
    """Reads a verified body as a drone state, raising BodyError when it is not
    a v1 JSON object, a field is missing or of the wrong kind, or its drone is
    not the topic's. Unknown fields are ignored."""
    fields = json_object(body)
    missing = [name for name in ("drone", "ts", "baro_m", *INTEGER_FIELDS) if name not in fields]
    if missing:
        raise BodyError(f"missing {', '.join(missing)}")
    if not isinstance(fields["drone"], str):
        raise BodyError("drone must be a string")
    for name in ("ts", *INTEGER_FIELDS):
        value = fields[name]
        # type() rather than isinstance(), since Python counts true as the integer 1.
        if type(value) is not int or abs(value) > LARGEST_INTEGER:
            raise BodyError(f"{name} must be an integer, not {printable(repr(value).encode())}")
    baro_m = fields["baro_m"]
    if type(baro_m) not in (int, float) or not is_finite(baro_m):
        raise BodyError(f"baro_m must be a finite number, not {printable(repr(baro_m).encode())}")
    if fields["drone"] != topic_drone:
        shown = printable(fields["drone"].encode())
        raise BodyError(f"drone {shown!r} is not the topic's {topic_drone!r}")
    return DroneState(
        drone=topic_drone,
        ts=fields["ts"],
        baro_m=float(baro_m),
        **{name: fields[name] for name in INTEGER_FIELDS},
    )
