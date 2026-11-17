"""Tests for CameraTurn: how far a turn slides the picture, so the tracker can
tell a turn from a sideways drift."""

import numpy as np
import pytest

from heimdall_drone.drift.camera_turn import CameraTurn


def test_a_right_turn_slides_the_picture_left():
    """Yaw counts up on a right turn, and the scene then slides left: 10
    degrees at the measured -14.6 px per degree is 146 px left."""
    assert CameraTurn().turn_px(10.0) == pytest.approx(-146.0)


def test_a_slide_that_matches_the_turn_is_no_drift():
    """A picture that slid exactly as far as the turn explains has not drifted."""
    turn = CameraTurn()
    assert turn.drift_px(-146.0, 10.0) == pytest.approx(0.0)
    assert turn.drift_px(-100.0, 10.0) == pytest.approx(46.0)


def test_px_per_degree_is_fitted_from_turning_windows():
    """Windows that turned 5 degrees or more give the slope; the rest are left
    out, since their slide is mostly drift."""
    rng = np.random.default_rng(3)
    turning = np.linspace(-30, 30, 40)
    turning = turning[np.abs(turning) >= 5]
    still = rng.uniform(-4, 4, 30)
    yaw = np.concatenate([turning, still])
    slide = np.concatenate(
        [-15.0 * turning + rng.normal(0, 5, len(turning)), rng.normal(0, 80, 30)]
    )
    fit = CameraTurn.fit(slide, yaw)
    assert fit.turn.px_per_deg == pytest.approx(-15.0, abs=0.3)
    assert fit.windows == len(turning)
    assert fit.correlation < -0.99


def test_a_flight_with_no_turns_cannot_be_fitted():
    """With no window turning 5 degrees or more there is nothing to fit."""
    with pytest.raises(ValueError, match="5 degrees"):
        CameraTurn.fit(np.array([10.0, -3.0]), np.array([1.0, -2.0]))
