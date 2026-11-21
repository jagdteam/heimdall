"""Tests for the camera numbers of a hover: pixels to centimeters, and the
slide and scale building up through the hover."""

import math

import numpy as np
import pytest

from heimdall_drone.drift.hover_camera import (
    FALLBACK_PX_PER_DEG,
    cumulative,
    forward_cm,
    px_per_degree,
    sideways_cm,
)
from heimdall_drone.drift.shift_series import ShiftSeries


def test_sideways_pixels_become_centimeters_at_the_wall_distance():
    """At 200 cm with 14.6 px per degree, 100 px is 100 x 200 x tan(1/14.6 deg): 24 cm."""
    expected = 100 * 200 * math.tan(math.radians(1 / 14.6))
    assert sideways_cm(100, 200, 14.6) == pytest.approx(expected)
    assert sideways_cm(100, 200, 14.6) == pytest.approx(23.9, abs=0.1)


def test_forward_centimeters_are_positive_toward_the_wall():
    """The picture grew 5%: 200 x (1 - 1/1.05) = 9.5 cm toward the wall. It
    shrank 5%: 200 x (1 - 1/0.95) = about -10.5 cm."""
    assert forward_cm(1.05, 200) == pytest.approx(9.52, abs=0.01)
    assert forward_cm(0.95, 200) == pytest.approx(-10.53, abs=0.01)
    assert forward_cm(1.0, 200) == 0.0


def test_the_px_per_degree_falls_back_when_the_flight_has_no_turns():
    """A series that never turns cannot be fitted, so 14.6 is used."""
    times = np.arange(40) * 0.125
    still = ShiftSeries(times, np.zeros(40), np.zeros(40), np.zeros(40))
    assert px_per_degree(still) == FALLBACK_PX_PER_DEG


def test_the_px_per_degree_is_read_from_the_turns_the_flight_made():
    """A flight turning faster and faster (yaw 4 t^2 degrees), the picture
    sliding 10 px per degree the other way, reads 10 px per degree."""
    times = np.arange(81) * 0.125
    yaw = 4.0 * times**2
    dx = -10.0 * np.diff(yaw, prepend=yaw[0])
    series = ShiftSeries(times, dx, np.zeros(81), yaw)
    assert px_per_degree(series) == pytest.approx(10.0, rel=0.01)


def test_the_slide_and_scale_build_up_from_zero_at_the_window_start():
    """Frames 0.125 s apart (33 of them) each sliding 2 px right, 1 px up, every
    15-frame step x1.01: the slide grows each frame, the scale at each full
    step (1.875 s and 3.75 s in) and stays flat after the last one."""
    times = np.arange(33) * 0.125
    series = ShiftSeries(
        times, np.full(33, 2.0), np.full(33, -1.0), np.zeros(33), np.full(33, 1.01)
    )
    at = np.array([0.0, 1.875, 3.75, 4.0])
    dx, dy, scale = cumulative(series, 0.0, 4.0, at)
    assert dx == pytest.approx([0.0, 30.0, 60.0, 64.0])
    assert dy == pytest.approx([0.0, -15.0, -30.0, -32.0])
    assert scale == pytest.approx([1.0, 1.01, 1.01**2, 1.01**2])
