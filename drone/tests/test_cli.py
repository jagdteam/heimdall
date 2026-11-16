"""Tests for the command line: python -m heimdall_drone reads a recording or
the relay and prints one summary line of what came through."""

import dataclasses
import subprocess
import sys

import pytest

from heimdall_drone.__main__ import FrameSummary, parse_args
from heimdall_drone.frames import H264Frames
from tests.samples import h264_stream, write_mp4


def run(*args: str) -> subprocess.CompletedProcess:
    """Runs python -m heimdall_drone with args and returns what it printed."""
    command = [sys.executable, "-m", "heimdall_drone", *args]
    return subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)


def test_a_recording_prints_its_frame_count_size_times_and_rate(tmp_path):
    """A recording's line gives its frames, size, first and last times, rate, and longest gap."""
    result = run("--file", str(write_mp4(tmp_path / "flight.mp4", 12)))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == (
        "12 frames, 160x120, 0.000 s to 0.367 s, 30.0 fps, longest gap 0.033 s"
    )


def test_a_missing_recording_exits_1_and_says_which(tmp_path):
    """A recording that is not there exits 1 with its name on stderr."""
    result = run("--file", str(tmp_path / "gone.mp4"))
    assert result.returncode == 1
    assert "gone.mp4" in result.stderr


def test_the_relay_and_a_file_cannot_be_read_together():
    """One source at a time."""
    with pytest.raises(SystemExit):
        parse_args(["--file", "flight.mp4", "--relay-port", "5000"])


def test_one_of_the_relay_or_a_file_is_needed():
    """With no source there is nothing to read."""
    with pytest.raises(SystemExit):
        parse_args([])


@pytest.mark.parametrize("idle_s", ["0", "-1", "nan"])
def test_an_idle_time_that_is_not_above_0_is_refused(idle_s):
    """An idle time of 0 or less would stop the relay at once, so it is refused."""
    with pytest.raises(SystemExit):
        parse_args(["--relay-port", "5000", "--idle-s", idle_s])


def test_no_frames_says_so():
    """With nothing read, the line says so."""
    assert FrameSummary().line() == "no frames"


def test_the_summary_adds_what_the_relay_skipped_and_could_not_decode():
    """From the relay, the line ends with the frames skipped, marked corrupt, and refused."""
    decoder = H264Frames()
    summary = FrameSummary()
    frames = decoder.feed(h264_stream(3), 10.0) + decoder.flush()
    for frame, time_s in zip(frames, [10.0, 10.25, 10.5], strict=True):
        summary.add(dataclasses.replace(frame, time_s=time_s))
    line = summary.line(skipped=4, corrupt=2, errors=1)
    assert line.startswith("3 frames, 160x120, 10.000 s to 10.500 s")
    assert line.endswith(
        "4 frames skipped before the first keyframe, 2 corrupt, 1 refused by the decoder"
    )
