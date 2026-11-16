"""Reads a flight recorded by Gjallarhorn: a JSONL file, one event per line,
of which the Tello state lines (about 10 a second) are what the replay needs.
The logs stay out of git (decision 0009 in the team brain).
"""

import json
from dataclasses import dataclass
from pathlib import Path

# Each state line's fields the replay reads, as Gjallarhorn names them, with
# the kind each must be: Tello's baro is a decimal, the rest whole numbers.
STATE_FIELDS = {"ms": int, "baro": float, "h": int, "tof": int, "bat": int, "time": int}


@dataclass(frozen=True)
class LoggedState:
    """One recorded Tello state: when, in ms into the session, and its values
    under the schema's names (docs/data-schema.md, Drone state)."""

    offset_ms: int
    baro_m: float
    h_cm: int
    tof_cm: int
    bat_pct: int
    motor_s: int


def read_flight_log(
    path: Path, from_s: float | None = None, to_s: float | None = None
) -> list[LoggedState]:
    """Reads every Tello state line in the log, in order, keeping those from
    from_s to to_s seconds into the session when given. Raises ValueError
    naming the file and line for a line that is not JSON or a state line with
    a field missing or of the wrong kind, and when no state is left."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ValueError(f"cannot read the flight log {path}: {error}") from error
    states = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(f"{path} line {number}: not JSON: {error}") from error
        if isinstance(event, dict) and event.get("type") == "state":
            state = parse_state(event, f"{path} line {number}")
            if within(state.offset_ms, from_s, to_s):
                states.append(state)
    if not states:
        raise ValueError(f"{path} has no Tello state lines in the window to replay")
    return states


def parse_state(event: dict, where: str) -> LoggedState:
    """Reads one state line's fields, raising ValueError naming where it is
    and the field when one is missing or of the wrong kind."""
    for name, kind in STATE_FIELDS.items():
        value = event.get(name)
        # bool is a kind of int in Python, and true is not a Tello value.
        is_number = isinstance(value, int | float) and not isinstance(value, bool)
        if not is_number or (kind is int and not isinstance(value, int)):
            raise ValueError(f"{where}: {name} must be {kind.__name__}, not {value!r}")
    return LoggedState(
        offset_ms=event["ms"],
        baro_m=float(event["baro"]),
        h_cm=event["h"],
        tof_cm=event["tof"],
        bat_pct=event["bat"],
        motor_s=event["time"],
    )


def within(offset_ms: int, from_s: float | None, to_s: float | None) -> bool:
    """True when offset_ms is inside the window from_s to to_s seconds, either end open."""
    if from_s is not None and offset_ms < from_s * 1000:
        return False
    return to_s is None or offset_ms <= to_s * 1000
