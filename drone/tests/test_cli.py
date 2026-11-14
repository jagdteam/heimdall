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
    result = run("--file", str(write_mp4(tmp_path / "flight.mp4", 12)))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == (
        "12 frames, 160x120, 0.000 s to 0.367 s, 30.0 fps, longest gap 0.033 s"
    )


def test_a_missing_recording_exits_1_and_says_which(tmp_path):
    result = run("--file", str(tmp_path / "gone.mp4"))
    assert result.returncode == 1
    assert "gone.mp4" in result.stderr


def test_the_relay_and_a_file_cannot_be_read_together():
    with pytest.raises(SystemExit):
        parse_args(["--file", "flight.mp4", "--relay-port", "5000"])


def test_one_of_the_relay_or_a_file_is_needed():
    with pytest.raises(SystemExit):
        parse_args([])


def test_no_frames_says_so():
    assert FrameSummary().line() == "no frames"


def test_the_summary_adds_what_the_relay_skipped_and_could_not_decode():
    decoder = H264Frames()
    summary = FrameSummary()
    frames = decoder.feed(h264_stream(3), 10.0) + decoder.flush()
    for frame, time_s in zip(frames, [10.0, 10.25, 10.5], strict=True):
        summary.add(dataclasses.replace(frame, time_s=time_s))
    line = summary.line(skipped=4, errors=1)
    assert line.startswith("3 frames, 160x120, 10.000 s to 10.500 s")
    assert line.endswith("4 frames skipped before the first keyframe, 1 decode error")
