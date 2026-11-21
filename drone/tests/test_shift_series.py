"""Tests for ShiftSeries: each frame's picture shift with the drone's yaw,
summed over a stretch of the flight."""

import numpy as np
import pytest

from heimdall_drone.drift.camera_turn import CameraTurn
from heimdall_drone.drift.shift_series import ShiftSeries


def series(dx: list[float], yaw: list[float] | None = None) -> ShiftSeries:
    """Frames 0.125 s apart from 0 s (exact in binary, so a window edge never
    lands a rounding error away from a frame), each slid dx[i] px right and
    0.5 px down since the frame before, facing yaw[i] degrees (0 by default)."""
    times = np.arange(len(dx)) * 0.125
    dy = np.full(len(dx), 0.5)
    return ShiftSeries(times, np.array(dx), dy, np.array(yaw if yaw else [0.0] * len(dx)))


def test_a_stretch_sums_the_slides_from_the_frame_at_its_start_to_the_frame_at_its_end():
    """From 0.05 s to 0.3 s the picture moves from frame 0 (the last one at or
    before the start) to frame 2: frame 1's and frame 2's slides."""
    shift = series([0, 1, 2, 3]).between(0.05, 0.3)
    assert (shift.frames, shift.dx, shift.dy) == (2, pytest.approx(3.0), pytest.approx(1.0))


def test_a_stretch_carries_the_yaw_change_over_the_same_frames():
    """The yaw change is taken at the same two frames as the slide."""
    shift = series([0, 1, 2, 3], yaw=[5, 6, 8, 20]).between(0.05, 0.3)
    assert shift.yaw_change_deg == pytest.approx(3.0)


def test_a_turn_that_explains_the_slide_leaves_no_drift():
    """A slide of 146 px left while yaw rose 10 degrees is the turn, not a drift."""
    shift = series([0.0] + [-14.6] * 10, yaw=[float(i) for i in range(11)]).between(0, 1.25)
    assert shift.drift_dx(CameraTurn()) == pytest.approx(0.0, abs=1e-9)


def test_windows_step_through_a_stretch():
    """1 s windows stepped by 0.5 s through 0 s to 2 s: three of them."""
    windows = series([1.0] * 21).windows(0.0, 2.0, length_s=1.0, step_s=0.5)
    assert [w.start_s for w in windows] == [0.0, 0.5, 1.0]
    assert [w.dx for w in windows] == pytest.approx([8.0, 8.0, 8.0])


def test_frames_with_no_shift_add_nothing_and_are_counted():
    """A frame the tracker could not read (NaN) adds nothing to the sum, and
    is counted so a stretch full of them is not mistaken for a still one."""
    shift = series([0, 1, float("nan"), 3]).between(0, 0.375)
    assert (shift.dx, shift.unread) == (pytest.approx(4.0), 1)


def test_a_stretch_multiplies_the_frame_scales_and_skips_unread_ones():
    """Two frames of x1.02 and one unread (NaN) frame give x1.0404; a series
    built without scales reads x1.0 (no zoom)."""
    scaled = series([1, 1, 1, 1])
    scaled.scale = np.array([1.5, 1.02, float("nan"), 1.02])
    assert scaled.between(0.05, 0.4).scale == pytest.approx(1.02 * 1.02)
    assert series([1, 1, 1, 1]).between(0.05, 0.4).scale == 1.0
