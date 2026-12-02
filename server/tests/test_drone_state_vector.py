"""Tests of the signed drone state test vector in tests/fixtures/drone-state-v1,
for the drone laptop's publisher to check its output against: the schema's
example drone state, signed with a throwaway key made only for it (its
public key is tello-01.pub there; the private key was never saved), and the
same state with h_cm written as 72.0, which the server drops as bad_body.
Each message is saved as its three parts, one per line, as in
docs/data-schema.md (Test vector), since secret scanners read a whole
compact message as a login token. Join the lines with "." to get it."""

from pathlib import Path

import pytest

from heimdall_server.checks import NodeKeys, Reason
from heimdall_server.drone_checks import DroneAccepted, DroneChecker, DroneRejected

VECTOR = Path(__file__).parent / "fixtures" / "drone-state-v1"
TOPIC = "heimdall/v1/drone/tello-01/state"
# The example's ts, so the vector is on time when checked at it.
VECTOR_TS = 1794212345702


def message(name: str) -> str:
    """The vector's message in the named file, its three lines joined with dots."""
    return ".".join((VECTOR / name).read_text().split())


def check(payload: str) -> DroneAccepted | DroneRejected:
    """Checks one message against the vector's public key, at the vector's ts."""
    checker = DroneChecker(NodeKeys.from_file(VECTOR / "tello-01.pub"))
    return checker.check(TOPIC, payload.encode(), VECTOR_TS)


def test_the_signed_drone_state_vector_is_accepted_with_its_values():
    """The schema's example drone state, signed, passes every check."""
    result = check(message("state.txt"))
    assert isinstance(result, DroneAccepted), result
    state = result.state
    assert (state.drone, state.ts, state.baro_m) == ("tello-01", VECTOR_TS, -23.41)
    assert (state.h_cm, state.tof_cm, state.bat_pct, state.motor_s) == (72, 81, 87, 42)


@pytest.mark.parametrize("index", range(len(message("state.txt"))))
def test_the_vector_is_rejected_after_any_one_character_change(index):
    """Changing any one character, the dots included, makes it fail a check."""
    original = message("state.txt")
    replacement = "A" if original[index] != "A" else "B"
    changed = original[:index] + replacement + original[index + 1 :]
    assert isinstance(check(changed), DroneRejected), f"accepted after changing {index}"


def test_a_whole_number_written_with_a_decimal_point_is_bad_body():
    """h_cm as 72.0 is signed correctly, but is not a JSON integer: bad_body."""
    result = check(message("state-decimal-h-cm.txt"))
    assert isinstance(result, DroneRejected)
    assert result.reason == Reason.BAD_BODY
    assert "h_cm must be an integer" in result.detail
