"""Tests for the report's live tracker line: a percent against a slide of a
few pixels means nothing, so a small camera slide is compared in pixels."""

from heimdall_drone.drift.flight_log import Stretch
from heimdall_drone.drift.live_csv import LiveRow
from heimdall_drone.drift.report_text import live_line
from heimdall_drone.drift.shift_series import Shift


def line_for(live_dx: float, camera_dx: float, camera_dy: float, live_dy: float = 0.0) -> str:
    """The live line for one live row (at 1 s) against a camera slide over 0 s to 2 s."""
    rows = [LiveRow(1.0, live_dx, live_dy, True)]
    shift = Shift(0.0, 2.0, 60, 0, camera_dx, camera_dy, 0.0)
    return live_line(rows, Stretch(0.0, 2.0), shift)


def test_a_camera_slide_of_5_px_or_more_is_compared_in_percent():
    """Live -110 px against camera -100 px: 10% (dy 20 against 25: -20%)."""
    text = line_for(-110.0, -100.0, 25.0, live_dy=20.0)
    assert "(-10.0% vs the camera slide)" in text
    assert "(-20.0% vs the camera slide)" in text


def test_a_camera_slide_under_5_px_is_compared_in_pixels():
    """Live -0.03 px against camera +0.3 px: 0.3 px off, not a percent of 0.3."""
    text = line_for(-0.03, 0.3, -4.9, live_dy=0.0)
    assert "dx -0.0 px (0.3 px off the camera slide)" in text
    assert "dy +0.0 px (4.9 px off the camera slide)" in text
