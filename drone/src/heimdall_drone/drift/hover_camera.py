"""The front camera's numbers for a hover: pixels to centimeters at a known
wall distance, and the slide and scale building up through the hover."""

import math

import numpy as np

from heimdall_drone.drift.camera_turn import CameraTurn
from heimdall_drone.drift.shift_series import ShiftSeries

# The picture's px per degree of yaw measured on flight-20261116-145134, used
# when a flight has too few turns to measure its own.
FALLBACK_PX_PER_DEG = 14.6


def px_per_degree(series: ShiftSeries) -> float:
    """How many pixels one degree of view spans, as the turn check measures it
    over one-second windows of the flight (the size of the fitted slide per
    degree of yaw); FALLBACK_PX_PER_DEG when too few windows turned to fit."""
    if len(series) == 0:
        return FALLBACK_PX_PER_DEG
    windows = series.windows(series.times_s[0], series.times_s[-1], 1.0, 1.0)
    slide = np.array([w.dx for w in windows])
    yaw = np.array([w.yaw_change_deg for w in windows])
    try:
        return abs(CameraTurn.fit(slide, yaw).turn.px_per_deg)
    except ValueError:
        return FALLBACK_PX_PER_DEG


def sideways_cm(px: float, wall_cm: float, px_per_deg: float) -> float:
    """A sideways or up-down slide of px pixels as centimeters on a flat wall
    wall_cm away: each pixel is one px_per_deg-th of a degree of view."""
    return px * wall_cm * math.tan(math.radians(1 / px_per_deg))


def forward_cm(scale: float, wall_cm: float) -> float:
    """How far the drone moved toward a wall wall_cm away when the picture
    grew by scale (the wall's distance fell from D to D / scale); positive is
    toward the wall, negative away."""
    return wall_cm * (1 - 1 / scale)


def cumulative(
    series: ShiftSeries, start_s: float, end_s: float, at_s: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The picture's slide dx, dy (px) and scale since start_s, at each time in
    at_s (seconds since 1970), read between frames (slide) or 0.5 s steps (scale)
    by a straight line. Frames and steps that could not be followed add nothing.
    Ends at the same totals as ShiftSeries.between for the same stretch."""
    rows = series.rows_between(start_s, end_s)
    times = np.concatenate([[start_s], series.times_s[rows]])
    dx = np.concatenate([[0.0], np.cumsum(np.nan_to_num(series.dx[rows]))])
    dy = np.concatenate([[0.0], np.cumsum(np.nan_to_num(series.dy[rows]))])
    scale_times, scale = series.scale_build_up(start_s, end_s)
    return (
        np.interp(at_s, times, dx),
        np.interp(at_s, times, dy),
        np.interp(at_s, scale_times, scale),
    )
