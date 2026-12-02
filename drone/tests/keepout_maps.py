"""Made-up depth maps for the keep-out tests, whose right answer is known.

Depth maps are 60 x 80 (rows x columns), in metres. Slice k covers columns
80k/7 to 80(k+1)/7: slice 3 is straight ahead, 0 is far left, 6 far right.
"""

import numpy as np

from heimdall_drone.depth.keepout import Box, KeepOut, KeepOutSignal, Settings, slice_columns

ROWS, COLS = 60, 80
# A 10 fps depth loop: one depth map every 100 ms.
FRAME_MS = 100


def room(distance_m: float = 3.0) -> np.ndarray:
    """An open room: everything the camera sees is distance_m away."""
    return np.full((ROWS, COLS), distance_m, dtype=np.float32)


def with_slices(depth: np.ndarray, slices: range, distance_m: float) -> np.ndarray:
    """The depth map with whole slices, top to bottom, at distance_m."""
    changed = depth.copy()
    for k in slices:
        start, end = slice_columns(COLS, k, 7)
        changed[:, start:end] = distance_m
    return changed


def with_patch(depth: np.ndarray, rows: slice, cols: slice, distance_m: float) -> np.ndarray:
    """The depth map with one rectangle of it at distance_m."""
    changed = depth.copy()
    changed[rows, cols] = distance_m
    return changed


# Straight ahead: slice 3, columns 34 to 45.
AHEAD = (slice(0, 60), slice(34, 46))
# A person in the middle of the picture, and one at the far left, as YOLO boxes them.
PERSON_AHEAD = Box(0.40, 0.20, 0.60, 0.90)
PERSON_LEFT = Box(0.00, 0.20, 0.12, 0.90)


class Feed:
    """Sends depth maps into a signal 100 ms apart, as a 10 fps depth loop would."""

    def __init__(self, settings: Settings | None = None) -> None:
        """A fresh signal with the given settings, at time 0."""
        self.signal = KeepOutSignal(settings or Settings())
        self.now_ms = 0

    def send(self, depth: np.ndarray, people: tuple[Box, ...] = (), times: int = 1) -> KeepOut:
        """Sends the same depth map the given number of times; returns the state after."""
        for _ in range(times):
            self.now_ms += FRAME_MS
            self.signal.take(depth, people, self.now_ms)
        return self.signal.state(self.now_ms)


# ---- One frame: how near is the nearest thing, slice by slice? ----


# Seen on the 2026-11-30 Tello walk: on about 1 frame in 20, Depth Anything V2
# Small squashes the whole picture into a flat sheet about 0.3 m away (spread
# 0.08 to 0.23 m, median 0.27 to 0.35 m) while the room is 1 to 3 m deep.


def collapsed() -> np.ndarray:
    """A collapsed depth map: the whole picture within a few cm of 0.3 m."""
    rng = np.random.default_rng(1)
    return (0.3 + rng.uniform(-0.05, 0.05, (ROWS, COLS))).astype(np.float32)
