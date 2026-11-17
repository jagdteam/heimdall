"""Tests for FlightLog: a Gjallarhorn flight log read for the drift tracker."""

import numpy as np
import pytest

from heimdall_drone.drift.flight_log import FlightLog, FlightLogError, Stretch
from tests.flight_logs import EPOCH, flight_log_lines, write_flight_log


def test_the_first_frame_time_comes_from_the_log(tmp_path):
    """The video's first frame time is the log's video-first-frame epochMs, in seconds."""
    log = FlightLog.from_path(write_flight_log(tmp_path / "f.jsonl", flight_log_lines()))
    assert log.first_frame_s == pytest.approx(EPOCH)


def test_a_log_with_no_video_says_so(tmp_path):
    """A flight flown without video has no first frame to line the video up with."""
    lines = [x for x in flight_log_lines() if x["type"] != "video-first-frame"]
    log = FlightLog.from_path(write_flight_log(tmp_path / "f.jsonl", lines))
    with pytest.raises(FlightLogError, match="video-first-frame"):
        _ = log.first_frame_s


def test_a_broken_line_names_the_file_and_line(tmp_path):
    """A line that is not JSON stops the read, naming where it is."""
    path = write_flight_log(tmp_path / "f.jsonl", flight_log_lines())
    path.write_text(path.read_text(encoding="utf-8") + "{not json\n", encoding="utf-8")
    with pytest.raises(FlightLogError, match=r"f\.jsonl line \d+"):
        FlightLog.from_path(path)


def test_a_hover_starts_a_second_after_the_sticks_center_and_ends_at_the_next_move():
    """Flying with the sticks at zero from 11 s to 17 s gives one hover from
    12 s (once the last move has settled) to 17 s; 18 s to the landing at
    20 s is under 4 s, so it is no hover."""
    log = FlightLog(flight_log_lines())
    assert log.hovers() == [Stretch(EPOCH + 12, EPOCH + 17)]


def test_yaw_is_unwrapped_across_the_half_turn():
    """The Tello reports yaw from -180 to 180 degrees; a turn across 180 keeps
    counting up instead of jumping back by 360."""
    log = FlightLog(flight_log_lines(yaws=[178, -179, -176]))
    times = EPOCH + np.array([0.0, 1.0, 2.0, 1.5])
    assert log.yaw_at(times) == pytest.approx([178, 181, 184, 182.5])


def test_the_still_stretch_runs_from_the_first_frame_to_takeoff():
    """Before takeoff the drone sits still with the video on: a stretch to
    check the tracker reads no motion."""
    log = FlightLog(flight_log_lines())
    assert log.before_takeoff() == Stretch(EPOCH, EPOCH + 8)
