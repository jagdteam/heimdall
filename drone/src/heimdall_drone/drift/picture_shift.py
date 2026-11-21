"""How far the picture moved from one video frame to the next."""

from collections import deque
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
# The picture's scale is measured over this many frames (0.5 s at 30 fps), not
# one frame at a time: a tiny bias in every frame pair would compound over a hover.
ANCHOR_FRAMES = 15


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
        return measure_pair(previous, gray)


def measure_pair(before: np.ndarray, after: np.ndarray) -> FrameMove | None:
    """How the picture changed from the grayscale frame before to the frame
    after (any two frames, not only neighbours): picks up to 200 corners in
    before and follows them into after, forward then back. None when fewer than
    MIN_FOLLOWED corners could be followed."""
    corners = cv2.goodFeaturesToTrack(before, MAX_CORNERS, CORNER_QUALITY, CORNER_SPACING_PX)
    if corners is None or len(corners) < MIN_FOLLOWED:
        return None
    found, status, _ = cv2.calcOpticalFlowPyrLK(before, after, corners, None)
    # Follow each corner back again: a true match returns to where it
    # started, a made-up one (on a blank or smeared frame) does not.
    back, back_status, _ = cv2.calcOpticalFlowPyrLK(after, before, found, None)
    round_trip = np.linalg.norm((back - corners).reshape(-1, 2), axis=1)
    followed = (status.ravel() == 1) & (back_status.ravel() == 1) & (round_trip < ROUND_TRIP_PX)
    if followed.sum() < MIN_FOLLOWED:
        return None
    moves = (found[followed] - corners[followed]).reshape(-1, 2)
    dx, dy = np.median(moves, axis=0)
    return FrameMove(float(dx), float(dy), _scale(corners[followed], found[followed]))


class AnchorScale:
    """The picture's scale over ANCHOR_FRAMES frames, for each frame in a row.
    Keeps the last ANCHOR_FRAMES + 1 frames (a few MB) so each new frame is
    measured against the one ANCHOR_FRAMES back."""

    def __init__(self) -> None:
        """Starts with no frame seen."""
        self._frames: deque[np.ndarray] = deque(maxlen=ANCHOR_FRAMES + 1)

    def step(self, gray: np.ndarray) -> float:
        """Takes the next grayscale frame and returns its scale against the
        frame ANCHOR_FRAMES before it; NaN before that frame exists, or when
        the scale could not be measured."""
        self._frames.append(gray)
        if len(self._frames) <= ANCHOR_FRAMES:
            return float("nan")
        move = measure_pair(self._frames[0], gray)
        return float("nan") if move is None else move.scale


def _scale(before: np.ndarray, after: np.ndarray) -> float:
    """The size change of the picture that best maps the corners before onto
    the corners after (shift, turn and scale, RANSAC against bad matches); NaN
    when no such fit exists."""
    matrix, _ = cv2.estimateAffinePartial2D(before, after, method=cv2.RANSAC)
    if matrix is None:
        return float("nan")
    # For a similarity matrix [[s*cos, -s*sin], [s*sin, s*cos]] the first column's length is s.
    return float(np.hypot(matrix[0, 0], matrix[1, 0]))
