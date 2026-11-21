"""How far the picture moved from one video frame to the next."""

from typing import NamedTuple

import cv2
import numpy as np

# Corners picked in each frame (Shi-Tomasi), and how strong and far apart they must be.
MAX_CORNERS = 200
CORNER_QUALITY = 0.01
CORNER_SPACING_PX = 8
# Fewer corners followed than this and the median means little, so no shift is given.
MIN_FOLLOWED = 10
# A corner followed forward then back must land this close to where it began.
ROUND_TRIP_PX = 1.0


class FrameMove(NamedTuple):
    """How the picture changed between two frames: the slide dx, dy in pixels
    (positive dx right, positive dy down) and the scale (above 1 = the picture
    grew, the drone moved toward the scene; NaN when it could not be fitted)."""

    dx: float
    dy: float
    scale: float


class PictureShift:
    """Measures the picture's slide between frames in a row: picks up to 200
    corners in the earlier frame, finds each one in the later frame with
    Lucas-Kanade optical flow, and takes the median move. The median ignores a
    few wrong matches, or a person walking through part of the view, as long
    as most corners sit on things that stay put."""

    def __init__(self) -> None:
        """Starts with no frame seen."""
        self._previous: np.ndarray | None = None

    def step(self, gray: np.ndarray) -> tuple[float, float] | None:
        """Takes the next frame as a grayscale array and returns how far the
        picture moved since the frame before, (dx, dy) in pixels: positive dx
        is right, positive dy is down. Returns None for the first frame, or when
        fewer than MIN_FOLLOWED corners could be followed (a blank or blurred view)."""
        move = self.measure(gray)
        return None if move is None else (move.dx, move.dy)

    def measure(self, gray: np.ndarray) -> FrameMove | None:
        """Like step(), but also gives the picture's scale change, so a drone
        moving toward or away from the scene shows. None in the same cases as step()."""
        previous, self._previous = self._previous, gray
        if previous is None:
            return None
        corners = cv2.goodFeaturesToTrack(previous, MAX_CORNERS, CORNER_QUALITY, CORNER_SPACING_PX)
        if corners is None or len(corners) < MIN_FOLLOWED:
            return None
        found, status, _ = cv2.calcOpticalFlowPyrLK(previous, gray, corners, None)
        # Follow each corner back again: a true match returns to where it
        # started, a made-up one (on a blank or smeared frame) does not.
        back, back_status, _ = cv2.calcOpticalFlowPyrLK(gray, previous, found, None)
        round_trip = np.linalg.norm((back - corners).reshape(-1, 2), axis=1)
        followed = (status.ravel() == 1) & (back_status.ravel() == 1) & (round_trip < ROUND_TRIP_PX)
        if followed.sum() < MIN_FOLLOWED:
            return None
        moves = (found[followed] - corners[followed]).reshape(-1, 2)
        dx, dy = np.median(moves, axis=0)
        return FrameMove(float(dx), float(dy), _scale(corners[followed], found[followed]))


def _scale(before: np.ndarray, after: np.ndarray) -> float:
    """The size change of the picture that best maps the corners before onto
    the corners after (shift, turn and scale, RANSAC against bad matches); NaN
    when no such fit exists."""
    matrix, _ = cv2.estimateAffinePartial2D(before, after, method=cv2.RANSAC)
    if matrix is None:
        return float("nan")
    # For a similarity matrix [[s*cos, -s*sin], [s*sin, s*cos]] the first column's length is s.
    return float(np.hypot(matrix[0, 0], matrix[1, 0]))
