"""Tests for the drone's height above the floor from a Gjallarhorn flight log:
each video frame gets the tof (cm) of the drone state nearest it in time."""

import json
from pathlib import Path

from heimdall_drone.depth.heights import Heights


def write_log(path: Path, entries: list[dict]) -> Path:
    """A flight log at path: one JSON object per line, as Gjallarhorn writes it."""
    path.write_text("\n".join(json.dumps(entry) for entry in entries) + "\n")
    return path


STATES = [
    {"ms": 1000, "type": "state", "tof": 10},
    {"ms": 1100, "type": "state", "tof": 40},
    {"ms": 1200, "type": "state", "tof": 80},
]


def test_no_log_knows_no_heights():
    """Without a flight log there is no height, not a made-up one."""
    assert Heights(None).at(0) is None


def test_lined_up_by_the_first_video_frame(tmp_path):
    """A line marking the first video frame is time 0 of the clip."""
    log = write_log(tmp_path / "f.jsonl", [{"ms": 1100, "type": "video-first-frame"}, *STATES])
    heights = Heights(log)
    assert heights.start_ms == 1100 and not heights.lined_up_by_state
    assert heights.at(0) == 40
    assert heights.at(100) == 80


def test_without_a_first_frame_line_the_first_state_is_time_0(tmp_path):
    """With no first-frame line, the clip is taken to start at the first drone state."""
    heights = Heights(write_log(tmp_path / "f.jsonl", STATES))
    assert heights.lined_up_by_state
    assert heights.at(0) == 10


def test_each_frame_gets_the_nearest_state(tmp_path):
    """Between two states, the nearer one counts; past the end, the last one."""
    heights = Heights(write_log(tmp_path / "f.jsonl", STATES))
    assert heights.at(40) == 10
    assert heights.at(60) == 40
    assert heights.at(5000) == 80


def test_lines_that_are_not_drone_states_are_ignored(tmp_path):
    """Commands, replies and states without a tof give no height."""
    entries = [{"ms": 900, "type": "send", "text": "command"}, {"ms": 950, "type": "state"}]
    heights = Heights(write_log(tmp_path / "f.jsonl", [*entries, *STATES]))
    assert heights.at(0) == 10
