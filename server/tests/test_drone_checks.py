"""Tests of the server's checks on each live drone state (docs/data-schema.md,
Drone state): the reading checks with the drone's two changes, bad_time
beyond 5 s either way and replay for a ts not newer than the last accepted."""

import json

import pytest

from heimdall_server.checks import LARGEST_INTEGER, NodeKeys, Reason
from heimdall_server.drone_checks import DroneAccepted, DroneChecker, DroneRejected
from tests.fake_drone import FakeDrone

TOPIC = "heimdall/v1/drone/tello-01/state"
NOW = 1_794_212_345_702


@pytest.fixture
def drone() -> FakeDrone:
    """A fake tello-01 laptop with a fresh key."""
    return FakeDrone()


@pytest.fixture
def checker(drone: FakeDrone) -> DroneChecker:
    """Checks drone states against the fake laptop's public key."""
    return DroneChecker(NodeKeys({"tello-01": drone.public_key}))


def body(fake: FakeDrone, **changes: object) -> dict:
    """The schema's example drone state at NOW, with the given fields changed;
    a value of None drops that field."""
    fields = fake.state_body(motor_s=42, baro_m=-23.41, h_cm=72, ts=NOW)
    for name, value in changes.items():
        if value is None:
            del fields[name]
        else:
            fields[name] = value
    return fields


def check(checker: DroneChecker, payload: str | bytes, now: int = NOW, topic: str = TOPIC):
    """Checks one message at now and returns the result."""
    raw = payload.encode() if isinstance(payload, str) else payload
    return checker.check(topic, raw, now)


def reason_of(result: DroneAccepted | DroneRejected) -> Reason | None:
    """The reject reason, or None when the state was accepted."""
    return result.reason if isinstance(result, DroneRejected) else None


def test_a_signed_state_is_accepted_with_its_values(checker, drone):
    """The schema's example state, signed by the laptop's key, passes every check."""
    result = check(checker, drone.sign(body(drone)))
    assert isinstance(result, DroneAccepted)
    state = result.state
    assert (state.drone, state.ts, state.baro_m, state.h_cm) == ("tello-01", NOW, -23.41, 72)
    assert (state.tof_cm, state.bat_pct, state.motor_s) == (82, 87, 42)


@pytest.mark.parametrize(
    "topic",
    [
        "heimdall/v1/drone/tello-02/state",
        "heimdall/v1/drone/TELLO/state",
        "heimdall/v1/drone/tello-01/other",
        "heimdall/v1/node/tello-01/reading",
    ],
)
def test_a_drone_with_no_key_is_unknown_id(checker, drone, topic):
    """A topic that names no drone with a key is dropped as unknown_id, counted as unknown."""
    result = check(checker, drone.sign(body(drone)), topic=topic)
    assert reason_of(result) == Reason.UNKNOWN_ID
    assert result.drone == "unknown"


@pytest.mark.parametrize(
    "payload",
    [b"not a jws", b"a.b", b"eyJhbGciOiJub25lIn0.e30.", b"\xff\xfe"],
)
def test_a_message_that_is_not_a_compact_jws_is_malformed(checker, payload):
    """Not three base64url parts, another header, or not ASCII: malformed."""
    assert reason_of(check(checker, payload)) == Reason.MALFORMED


def test_a_state_signed_by_another_key_is_bad_signature(checker):
    """A state signed by any key but the laptop's is dropped as bad_signature."""
    other = FakeDrone()
    assert reason_of(check(checker, other.sign(body(other)))) == Reason.BAD_SIGNATURE


def test_a_changed_body_is_bad_signature(checker, drone):
    """Changing the body after signing, such as a lower height, breaks the signature."""
    header, _, signature = drone.sign(body(drone)).split(".")
    forged = drone.sign(body(drone, h_cm=10)).split(".")[1]
    assert reason_of(check(checker, f"{header}.{forged}.{signature}")) == Reason.BAD_SIGNATURE


@pytest.mark.parametrize(
    "changes",
    [
        {"v": 2},
        {"v": True},
        {"drone": "tello-02"},
        {"ts": None},
        {"baro_m": None},
        {"motor_s": None},
        {"baro_m": "high"},
        {"baro_m": True},
        {"h_cm": 72.5},
        {"tof_cm": False},
        {"bat_pct": "87"},
        {"motor_s": 2**63},
        {"ts": 1.5},
        # Whole numbers written with a decimal point are still not integers.
        {"h_cm": 72.0},
        {"ts": float(NOW)},
        {"ts": True},
        {"ts": str(NOW)},
        {"drone": 1},
        {"bat_pct": [87]},
        {"motor_s": -(2**63)},
        # A whole number too large for a float: JSON allows it, math.isfinite overflows.
        {"baro_m": 10**400},
    ],
)
def test_a_body_the_schema_does_not_allow_is_bad_body(checker, drone, changes):
    """A wrong version, another drone's id, a missing field, or one of the wrong kind."""
    assert reason_of(check(checker, drone.sign(body(drone, **changes)))) == Reason.BAD_BODY


@pytest.mark.parametrize(
    "changes",
    [
        {"baro_m": 40},
        {"baro_m": -0.0},
        {"h_cm": -5},
        {"tof_cm": 0},
        {"motor_s": LARGEST_INTEGER},
    ],
)
def test_the_edges_the_schema_allows_are_accepted(checker, drone, changes):
    """A whole baro_m, a negative height, and the largest integer InfluxDB stores."""
    assert isinstance(check(checker, drone.sign(body(drone, **changes))), DroneAccepted)


@pytest.mark.parametrize(
    "raw",
    [b"not json", b"[1,2]", b'{"v":1,"baro_m":NaN}', b'{"v":1,"drone":"tello-01","baro_m":1e400}'],
)
def test_a_body_that_is_not_a_json_object_is_bad_body(checker, drone, raw):
    """A signed body that is not a JSON object, or holds NaN, is bad_body."""
    assert reason_of(check(checker, drone.sign(raw))) == Reason.BAD_BODY


def test_unknown_fields_are_ignored(checker, drone):
    """Receivers ignore unknown fields (docs/data-schema.md, Conventions)."""
    fields = body(drone)
    fields["yaw_deg"] = 12
    assert isinstance(check(checker, drone.sign(fields)), DroneAccepted)


def test_a_ts_not_newer_than_the_last_accepted_is_replay(checker, drone):
    """Once a state is accepted, the same ts or an older one is a replay."""
    first = check(checker, drone.sign(body(drone)))
    checker.accepted(first.state)
    assert reason_of(check(checker, drone.sign(body(drone)))) == Reason.REPLAY
    assert reason_of(check(checker, drone.sign(body(drone, ts=NOW - 1)))) == Reason.REPLAY
    assert isinstance(check(checker, drone.sign(body(drone, ts=NOW + 1))), DroneAccepted)


def test_the_same_message_sent_again_is_replay_not_duplicate(checker, drone):
    """A drone state has no duplicates: the same signed message again is a replay."""
    message = drone.sign(body(drone))
    checker.accepted(check(checker, message).state)
    assert reason_of(check(checker, message)) == Reason.REPLAY


def test_a_rejected_state_does_not_move_the_last_accepted(checker, drone):
    """Only accepted() moves the last accepted ts, so a check alone changes nothing."""
    check(checker, drone.sign(body(drone)))
    assert isinstance(check(checker, drone.sign(body(drone))), DroneAccepted)


@pytest.mark.parametrize("offset_ms", [-5001, 5001, -60_000, 60_000])
def test_a_ts_more_than_5_s_from_the_server_clock_is_bad_time(checker, drone, offset_ms):
    """Drone state is live only: more than 5 s off either way is bad_time."""
    message = drone.sign(body(drone, ts=NOW + offset_ms))
    assert reason_of(check(checker, message)) == Reason.BAD_TIME


@pytest.mark.parametrize("offset_ms", [-60_000, 60_000])
def test_a_bad_time_detail_says_the_laptops_clock_looks_off(checker, drone, offset_ms):
    """A state dropped as bad_time most likely means the laptop's clock is
    off, so the detail says by how much, in seconds, and what to check."""
    result = check(checker, drone.sign(body(drone, ts=NOW + offset_ms)))
    assert f"{offset_ms / 1000:+.1f} s" in result.detail
    assert "the laptop's clock looks off; check its time sync" in result.detail


@pytest.mark.parametrize("offset_ms", [-5000, 0, 5000])
def test_a_ts_within_5_s_is_on_time(checker, drone, offset_ms):
    """Exactly 5 s off either way is still on time."""
    message = drone.sign(body(drone, ts=NOW + offset_ms))
    assert isinstance(check(checker, message), DroneAccepted)


def test_checks_run_in_the_schema_order(checker, drone):
    """A replayed state that is also late is replay, the earlier check."""
    checker.accepted(check(checker, drone.sign(body(drone))).state)
    late = drone.sign(body(drone, ts=NOW - 10_000))
    assert reason_of(check(checker, late)) == Reason.REPLAY


def test_a_bad_body_detail_is_safe_to_print(checker, drone):
    """The detail of a drop never carries control characters from the body."""
    result = check(checker, drone.sign(json.dumps({"v": "\x1b[2J"}).encode()))
    assert reason_of(result) == Reason.BAD_BODY
    assert "\x1b" not in result.detail
