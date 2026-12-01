"""Tests for running the depth model and the keep-out signal over a recorded
flight, with a stand-in model whose depth maps are known."""

import numpy as np
import pytest
from PIL import Image

from heimdall_drone.depth.heights import Heights
from heimdall_drone.depth.keepout import KeepOut
from heimdall_drone.depth.run import Outputs, every_nth, run, summary
from heimdall_drone.depth.video_out import VideoWriter
from heimdall_drone.recording import read_recording
from tests.samples import write_image_mp4


class Scripted:
    """A stand-in depth model: an open room 3 m away, with a wall 0.7 m away
    filling the picture from the given frame on. (A flat wall nearer than
    0.6 m would be taken for a collapsed frame and skipped.)"""

    def __init__(self, wall_from: int) -> None:
        """Counts the frames it is given, from 0."""
        self.wall_from, self.calls = wall_from, 0
        self.timings_s: list[float] = []

    def depth(self, image: Image.Image) -> np.ndarray:
        """The room, or the wall once wall_from frames have gone by."""
        distance = 0.7 if self.calls >= self.wall_from else 3.0
        self.calls += 1
        self.timings_s.append(0.05)
        return np.full((60, 80), distance, dtype=np.float32)


def clip(tmp_path, count: int = 20):
    """A recorded flight of count gray frames at 30 fps."""
    image = np.full((120, 160, 3), 100, dtype=np.uint8)
    return write_image_mp4(tmp_path / "flight.mp4", image, count)


def test_the_signal_clears_then_raises_keep_out_when_a_wall_comes_close(tmp_path):
    """An open room turns the signal CLEAR; a wall under 1 m then raises KEEP_OUT."""
    report = run(read_recording(clip(tmp_path)), Scripted(10), Heights(None), Outputs())
    states = [state for _, state, *_ in report.changes]
    assert states == [KeepOut.UNKNOWN, KeepOut.CLEAR, KeepOut.KEEP_OUT]
    assert report.frames == 20 and report.nearest_m[-1] == pytest.approx(0.7)


def test_every_nth_frame_is_used(tmp_path):
    """With --every 3, frames 0, 3, 6 ... reach the model."""
    model = Scripted(99)
    run(every_nth(read_recording(clip(tmp_path)), 3), model, Heights(None), Outputs())
    assert model.calls == 7


def test_pictures_and_a_video_are_written(tmp_path):
    """--video writes one frame per frame run; --pictures saves at each change."""
    video = VideoWriter(tmp_path / "out.mp4", 30)
    run(read_recording(clip(tmp_path)), Scripted(10), Heights(None), Outputs(video, tmp_path))
    video.close()
    assert sum(1 for _ in read_recording(tmp_path / "out.mp4")) == 20
    assert len(list(tmp_path.glob("frame-*.png"))) == 3


def test_the_summary_reports_speed_distances_and_changes(tmp_path):
    """The printed report has the frame count, the speed, the distances, and each change."""
    model = Scripted(10)
    report = run(read_recording(clip(tmp_path)), model, Heights(None), Outputs())
    text = "\n".join(summary(report, model.timings_s, with_log=False))
    assert "20 frames" in text and "20.0 fps" in text
    assert "min 0.70 m" in text and "max 3.00 m" in text
    assert "KEEP_OUT" in text and "object at 0.70 m" in text
