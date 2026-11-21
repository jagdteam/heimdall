"""A sanity check on a hover's picture scale: measured straight between the
hover's first and last frame, to set beside the product of 0.5 s steps."""

import math
from pathlib import Path

import numpy as np

from heimdall_drone.drift.flight_log import Stretch
from heimdall_drone.drift.picture_shift import measure_pair
from heimdall_drone.drift.shift_series import ShiftSeries
from heimdall_drone.recording import read_recording

# The two scales disagree when they differ by more than this share.
DISAGREE_SHARE = 0.05


def direct_scales(series: ShiftSeries, video: Path, windows: list[Stretch]) -> list[float]:
    """For each window, the picture's scale from its first frame to its last
    (the two frames ShiftSeries.between compares), NaN when the two cannot be
    matched (a long hover may move too far for that). Reads the video once and
    keeps only the frames asked for. Raises RecordingError when it cannot be read."""
    wanted = [series.frame_range(window.start_s, window.end_s) for window in windows]
    needed = {index for pair in wanted for index in pair}
    grays: dict[int, np.ndarray] = {}
    for frame in read_recording(video):
        if frame.index in needed:
            grays[frame.index] = frame.video.to_ndarray(format="gray")
        if frame.index >= max(needed, default=0):
            break  # No later frame is asked for.
    return [_scale_between(grays.get(first), grays.get(last)) for first, last in wanted]


def _scale_between(first: np.ndarray | None, last: np.ndarray | None) -> float:
    """The scale from the first frame to the last; NaN when a frame is missing
    from the video or no scale could be fitted."""
    if first is None or last is None:
        return float("nan")
    move = measure_pair(first, last)
    return float("nan") if move is None else move.scale


def disagreement_note(anchored: float, direct: float) -> str:
    """A note for the report when the anchored and direct scales differ by
    more than 5%; empty when they agree or the direct one is not known."""
    if math.isnan(anchored) or math.isnan(direct):
        return ""
    if abs(anchored - direct) / direct > DISAGREE_SHARE:
        return " (disagree, check the side video)"
    return ""
