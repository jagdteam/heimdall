"""How far the picture moved from one video frame to the next."""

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
        return float(dx), float(dy)
