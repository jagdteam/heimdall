"""Tests for read_recording: a recorded flight's frames come out in order, each
with its time from the start of the recording."""

import pytest

from heimdall_drone.recording import RecordingError, read_recording
from tests.samples import (
    FPS,
    HEIGHT,
    WIDTH,
    bright_quarter,
    corner_image,
    frame_index,
    write_image_mp4,
    write_mp4,
)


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


@pytest.mark.parametrize(
    ("rotation", "corner", "upright_size"),
    [
        # A phone's portrait clip: turned a quarter clockwise, top left lands top right.
        (-90, "top right", (HEIGHT, WIDTH)),
        (90, "bottom left", (HEIGHT, WIDTH)),
        (180, "bottom right", (WIDTH, HEIGHT)),
    ],
)
def test_a_flagged_clip_comes_out_upright(tmp_path, rotation, corner, upright_size):
    """A phone stores a portrait clip sideways with a rotation flag; bgr()
    turns it upright as a player shows it, and width and height are upright too."""
    clip = write_image_mp4(tmp_path / "turned.mp4", corner_image(), 2, rotation=rotation)
    frame = next(read_recording(clip))
    image = frame.bgr()
    assert bright_quarter(image) == corner
    assert (frame.width, frame.height) == upright_size
    assert image.shape == (upright_size[1], upright_size[0], 3)


def test_an_unflagged_clip_is_left_as_it_is(tmp_path):
    """A clip with no rotation flag, as the Tello's, comes out unchanged."""
    clip = write_image_mp4(tmp_path / "level.mp4", corner_image(), 2)
    image = next(read_recording(clip)).bgr()
    assert image.shape == (HEIGHT, WIDTH, 3)
    assert bright_quarter(image) == "top left"


def test_bgr_can_shrink_a_big_frame_keeping_its_shape(tmp_path):
    """bgr(max_side) shrinks a frame so its longer side is max_side, so a
    phone's 4K clip runs as fast as the Tello's 960 x 720."""
    clip = write_image_mp4(tmp_path / "portrait.mp4", corner_image(), 2, rotation=-90)
    frame = next(read_recording(clip))
    assert frame.bgr(max_side=80).shape == (80, 60, 3)
    assert frame.bgr(max_side=1000).shape == (WIDTH, HEIGHT, 3)
