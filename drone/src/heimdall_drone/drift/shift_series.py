"""Every frame's picture shift in a recorded flight, with the drone's yaw at
that frame, summed over any stretch of the flight."""

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from heimdall_drone.drift.camera_turn import CameraTurn
from heimdall_drone.drift.flight_log import FlightLog
from heimdall_drone.drift.picture_shift import ANCHOR_FRAMES, AnchorScale, PictureShift
from heimdall_drone.recording import read_recording


@dataclass(frozen=True)
class Shift:
    """How far the picture moved over a stretch, start_s to end_s in seconds
    since 1970: frames counted (unread of them could not be followed and add
    nothing), the slide dx and dy in pixels, how far the drone turned, and the
    picture's scale change (above 1: it grew, the drone moved toward the scene;
    1.0 when no step could be fitted), the product of 0.5 s steps (see
    ShiftSeries.step_rows)."""

    start_s: float
    end_s: float
    frames: int
    unread: int
    dx: float
    dy: float
    yaw_change_deg: float
    scale: float = 1.0

    def drift_dx(self, turn: CameraTurn) -> float:
        """The sideways slide left once the turn is taken out: the drift."""
        return turn.drift_px(self.dx, self.yaw_change_deg)


class ShiftSeries:
    """One row per video frame after the first: its time in seconds since
    1970, how far the picture moved since the frame before (dx, dy in pixels,
    NaN when it could not be followed), the drone's yaw then in degrees, and the
    picture's scale change over the ANCHOR_FRAMES frames up to this one (scale_15;
    NaN for the first rows and when it could not be measured)."""

    def __init__(
        self,
        times_s: np.ndarray,
        dx: np.ndarray,
        dy: np.ndarray,
        yaw_deg: np.ndarray,
        scale_15: np.ndarray | None = None,
    ):
        """Keeps the rows, which must be in time order. With no scale_15 given,
        every row reads as 1.0 (no zoom)."""
        self.times_s, self.dx, self.dy, self.yaw_deg = times_s, dx, dy, yaw_deg
        self.scale_15 = np.ones(len(times_s)) if scale_15 is None else scale_15

    @classmethod
    def from_recording(cls, log: FlightLog, video: Path) -> "ShiftSeries":
        """Follows the picture through every frame of a recorded flight's
        video, timing each frame from the log's first frame. Raises
        RecordingError when the video cannot be read."""
        tracker, anchor = PictureShift(), AnchorScale()
        first = log.first_frame_s
        times, dx, dy, scale_15 = [], [], [], []
        for frame in read_recording(video):
            gray = frame.video.to_ndarray(format="gray")
            shift, anchored = tracker.measure(gray), anchor.step(gray)
            if frame.index == 0:
                continue  # Nothing to compare the first frame with.
            times.append(first + frame.time_s)
            dx.append(shift.dx if shift else np.nan)
            dy.append(shift.dy if shift else np.nan)
            scale_15.append(anchored)
        times_s = np.array(times)
        return cls(times_s, np.array(dx), np.array(dy), log.yaw_at(times_s), np.array(scale_15))

    def __len__(self) -> int:
        """How many rows (frames after the first) the series holds."""
        return len(self.times_s)

    def between(self, start_s: float, end_s: float) -> Shift:
        """How far the picture moved from the last frame at or before start_s
        to the last frame at or before end_s, and how far the drone turned
        between those same two frames."""
        first, last = self._frames_at(start_s, end_s)
        rows = slice(first + 1, last + 1)
        unread = int(np.isnan(self.dx[rows]).sum())
        dx, dy = float(np.nansum(self.dx[rows])), float(np.nansum(self.dy[rows]))
        # A stretch starting before the series takes the yaw at its first row.
        yaw_change = float(self.yaw_deg[last] - self.yaw_deg[max(first, 0)]) if last >= 0 else 0.0
        steps = self.scale_15[self.step_rows(start_s, end_s)]
        scale = float(np.prod(steps[~np.isnan(steps)]))  # A step not measured adds nothing.
        return Shift(start_s, end_s, max(last - first, 0), unread, dx, dy, yaw_change, scale)

    def step_rows(self, start_s: float, end_s: float) -> np.ndarray:
        """The rows whose scale_15 add up to a stretch's scale: the stretch's
        start frame plus 15, 30, 45 frames and so on, up to its end frame. Any
        frames left after the last full step (under 0.5 s) are not counted: the
        ring buffer keeps only the last 15 frames, so a scale from a step's end
        to a stretch's end frame cannot be measured after the video has passed."""
        first, last = self._frames_at(start_s, end_s)
        return np.arange(first + ANCHOR_FRAMES, last + 1, ANCHOR_FRAMES, dtype=int)

    def scale_build_up(self, start_s: float, end_s: float) -> tuple[np.ndarray, np.ndarray]:
        """The times (seconds since 1970) and the running scale at the start of
        a stretch (x1.0) and after each of its steps; ends at between()'s scale."""
        rows = self.step_rows(start_s, end_s)
        steps = np.nan_to_num(self.scale_15[rows], nan=1.0)
        return (
            np.concatenate([[start_s], self.times_s[rows]]),
            np.concatenate([[1.0], np.cumprod(steps)]),
        )

    def _frames_at(self, start_s: float, end_s: float) -> tuple[int, int]:
        """The index of the last frame at or before start_s and of the last at
        or before end_s (-1 when none is)."""
        first = int(np.searchsorted(self.times_s, start_s, side="right")) - 1
        last = int(np.searchsorted(self.times_s, end_s, side="right")) - 1
        return first, last

    def frame_range(self, start_s: float, end_s: float) -> tuple[int, int]:
        """The video frame numbers (counted from 0; row r is frame r + 1) of
        the last frame at or before start_s and of the last at or before end_s,
        the two frames between() compares (frame 0 when none is that early)."""
        first, last = self._frames_at(start_s, end_s)
        return first + 1, last + 1

    def rows_between(self, start_s: float, end_s: float) -> slice:
        """The rows between() adds up for the same stretch, so a chart of the
        build-up ends at the same numbers as the stretch's totals."""
        first, last = self._frames_at(start_s, end_s)
        return slice(first + 1, last + 1)

    def windows(self, start_s: float, end_s: float, length_s: float, step_s: float) -> list[Shift]:
        """Shifts over windows length_s long, one every step_s, that fit
        between start_s and end_s."""
        count = int(np.floor((end_s - start_s - length_s) / step_s + 1e-9)) + 1
        starts = [start_s + index * step_s for index in range(max(count, 0))]
        return [self.between(start, start + length_s) for start in starts]

    def write_csv(self, path: Path, turn: CameraTurn) -> None:
        """Writes one row per frame: time, slide, yaw, and the sideways slide
        left once that frame's turn is taken out."""
        turned = np.diff(self.yaw_deg, prepend=self.yaw_deg[:1])
        drift = self.dx - turn.turn_px(turned)
        with Path(path).open("w", newline="", encoding="utf-8") as file:
            out = csv.writer(file)
            out.writerow(["time_s", "dx_px", "dy_px", "yaw_deg", "drift_dx_px"])
            for row in zip(self.times_s, self.dx, self.dy, self.yaw_deg, drift, strict=True):
                out.writerow([f"{row[0]:.3f}", *(f"{value:.3f}" for value in row[1:])])
