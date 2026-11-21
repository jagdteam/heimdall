"""Tests of reading a Gjallarhorn flight log (JSONL): only the Tello state
lines count, each with its time into the session, and a broken line stops
the replay with its line number rather than being skipped without a word."""

import json
from pathlib import Path

import pytest

from heimdall_server.flightlog import LoggedState, read_flight_log


def state_line(ms: int, baro: float = 43.56, h: int = 0, tof: int = 10, time: int = 0) -> dict:
    """One Tello state line as Gjallarhorn logs it."""
    return {
        "t": "2026-11-06T21:14:10.499Z",
        "ms": ms,
        "type": "state",
        "raw": f"tof:{tof};h:{h};bat:81;baro:{baro};time:{time};",
        "tof": tof,
        "h": h,
        "bat": 81,
        "baro": baro,
        "time": time,
    }


def write_log(path: Path, lines: list) -> Path:
    """Writes the lines as JSONL, dicts as JSON and strings as they are."""
    text = "".join((json.dumps(line) if isinstance(line, dict) else line) + "\n" for line in lines)
    path.write_text(text)
    return path


def test_state_lines_are_read_with_their_time_into_the_session(tmp_path):
    """Each state line becomes one logged state; session, send, and other lines are skipped."""
    log = write_log(
        tmp_path / "flight.jsonl",
        [
            {"t": "x", "ms": 1, "type": "session", "mode": "real"},
            state_line(195, baro=43.56),
            {"t": "x", "ms": 300, "type": "send", "port": 8889, "text": "takeoff"},
            state_line(389, baro=44.05, h=10, tof=26, time=1),
        ],
    )
    assert read_flight_log(log) == [
        LoggedState(offset_ms=195, baro_m=43.56, h_cm=0, tof_cm=10, bat_pct=81, motor_s=0),
        LoggedState(offset_ms=389, baro_m=44.05, h_cm=10, tof_cm=26, bat_pct=81, motor_s=1),
    ]


def test_a_window_keeps_only_the_states_inside_it(tmp_path):
    """--from and --to pick one flight out of a session, in seconds into it."""
    log = write_log(tmp_path / "flight.jsonl", [state_line(ms) for ms in (500, 1500, 2500, 3500)])
    window = read_flight_log(log, from_s=1.0, to_s=3.0)
    assert [logged.offset_ms for logged in window] == [1500, 2500]


@pytest.mark.parametrize(
    ("line", "complaint"),
    [
        ("not json", "line 2"),
        ({**state_line(200), "baro": "high"}, "line 2: baro"),
        ({key: value for key, value in state_line(200).items() if key != "time"}, "line 2: time"),
        ({**state_line(200), "h": 1.5}, "line 2: h"),
        ({**state_line(200), "baro": True}, "line 2: baro"),
        ({**state_line(200), "ms": "soon"}, "line 2: ms"),
    ],
)
def test_a_broken_line_stops_the_read_with_its_line_number(tmp_path, line, complaint):
    """A line that is not JSON, or a state line with a field missing or of the
    wrong kind, raises ValueError naming the file and the line."""
    log = write_log(tmp_path / "flight.jsonl", [state_line(100), line])
    with pytest.raises(ValueError, match=complaint):
        read_flight_log(log)


def test_a_log_with_no_states_in_the_window_is_refused(tmp_path):
    """Nothing to replay is an error, not a replay that does nothing."""
    log = write_log(tmp_path / "flight.jsonl", [state_line(100)])
    with pytest.raises(ValueError, match="no Tello state"):
        read_flight_log(log, from_s=5.0)


def test_a_missing_log_is_refused_by_name(tmp_path):
    """No file at the path is a clear error naming it."""
    with pytest.raises(ValueError, match="flight.jsonl"):
        read_flight_log(tmp_path / "flight.jsonl")
