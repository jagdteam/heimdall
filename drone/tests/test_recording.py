"""Tests for read_recording: a recorded flight's frames come out in order, each
with its time from the start of the recording."""

import pytest

from heimdall_drone.recording import RecordingError, read_recording
from tests.samples import FPS, frame_index, write_mp4


def test_every_frame_of_an_mp4_comes_out_with_its_time(tmp_path):
    """Each frame comes out once, in order, 1/30 s after the one before."""
    frames = list(read_recording(write_mp4(tmp_path / "flight.mp4", 12)))
    assert [frame_index(frame.bgr().mean()) for frame in frames] == list(range(12))
    assert [frame.index for frame in frames] == list(range(12))
    for index, frame in enumerate(frames):
        assert frame.time_s == pytest.approx(index / FPS, abs=1e-3)


def test_times_count_from_the_first_frame_when_the_files_clock_starts_later(tmp_path):
    """A recording whose first frame is 2 s into its own clock still starts at 0."""
    recording = write_mp4(tmp_path / "flight.mp4", 5, first_pts=2 * FPS)
    times = [frame.time_s for frame in read_recording(recording)]
    assert times == pytest.approx([index / FPS for index in range(5)], abs=1e-3)


def test_a_missing_file_says_which(tmp_path):
    """A recording that is not there is refused with its name."""
    missing = tmp_path / "no-such-flight.mp4"
    with pytest.raises(RecordingError, match="no-such-flight.mp4"):
        list(read_recording(missing))


def test_a_file_that_is_not_video_is_refused(tmp_path):
    """A file that is not video is refused with its name."""
    notes = tmp_path / "notes.mp4"
    notes.write_text("not a video\n")
    with pytest.raises(RecordingError, match="notes.mp4"):
        list(read_recording(notes))
