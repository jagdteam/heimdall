"""A Gjallarhorn flight log, read for the drift tracker: when the video's first
frame arrived, the drone's yaw over time, and the hovers (stretches flown with
the sticks at zero)."""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

# A hover shorter than this, counted from the sticks centering, is left out.
MIN_HOVER_S = 4.0
# The drone takes about this long to settle after the last stick move, so a
# hover's measured stretch starts this much after the sticks center.
SETTLE_S = 1.0
# The rc line Gjallarhorn logs when every stick is centered.
STICKS_AT_ZERO = "rc 0 0 0 0"


class FlightLogError(Exception):
    """A flight log that cannot be used: unreadable, or missing what is needed."""


@dataclass(frozen=True)
class Stretch:
    """A stretch of the flight, from start_s to end_s in seconds since 1970."""

    start_s: float
    end_s: float

    @property
    def duration_s(self) -> float:
        """How long the stretch lasts, in seconds."""
        return self.end_s - self.start_s


def line_seconds(line: dict) -> float:
    """A log line's time ("t", ISO 8601 in UTC) in seconds since 1970."""
    return datetime.fromisoformat(line["t"]).timestamp()


class FlightLog:
    """One flight's Gjallarhorn log: one JSON object per line, each with its
    time "t" and its "type" (state, rc, phase, video-first-frame, and more)."""

    def __init__(self, lines: list[dict]) -> None:
        """Keeps the log's lines, in the order they were written."""
        self._lines = lines
        states = [line for line in lines if line["type"] == "state"]
        self._state_s = np.array([line_seconds(line) for line in states])
        # The Tello reports yaw from -180 to 180; unwrapping keeps a turn past
        # 180 counting on instead of jumping by 360.
        self._yaw = np.degrees(np.unwrap(np.radians([line["yaw"] for line in states])))

    @classmethod
    def from_path(cls, path: Path) -> "FlightLog":
        """Reads the log at path. Raises FlightLogError naming the file and
        line when a line is not JSON, or the file cannot be read."""
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as error:
            raise FlightLogError(f"{path}: cannot read it: {error}") from error
        lines = []
        for number, raw in enumerate(text.splitlines(), start=1):
            try:
                lines.append(json.loads(raw))
            except json.JSONDecodeError as error:
                raise FlightLogError(f"{path} line {number}: not JSON: {error}") from error
        return cls(lines)

    @property
    def lines(self) -> list[dict]:
        """Every line of the log, in the order written (read only: do not change them)."""
        return self._lines

    @property
    def first_frame_s(self) -> float:
        """When the video's first frame arrived, in seconds since 1970; a
        recording's frame times count from it. Raises FlightLogError when the
        log has no video-first-frame line (the flight had no video)."""
        for line in self._lines:
            if line["type"] == "video-first-frame":
                return line["epochMs"] / 1000
        raise FlightLogError("the log has no video-first-frame line, so no video to line up")

    def yaw_at(self, times_s: np.ndarray) -> np.ndarray:
        """The drone's yaw in degrees at each time, unwrapped and read between
        state packets (about 10 a second) by a straight line."""
        if len(self._state_s) == 0:
            raise FlightLogError("the log has no state lines, so no yaw")
        return np.interp(times_s, self._state_s, self._yaw)

    def hovers(self) -> list[Stretch]:
        """Each stretch flown with the sticks at zero for MIN_HOVER_S or more,
        from SETTLE_S after the sticks centered to the next stick move or the
        end of flying."""
        hovers = []
        for start, end in self._zero_stick_stretches():
            if end - start >= MIN_HOVER_S:
                hovers.append(Stretch(start + SETTLE_S, end))
        return hovers

    def _zero_stick_stretches(self) -> list[tuple[float, float]]:
        """(start, end) of each stretch flown with every stick centered."""
        stretches, flying, start = [], False, None
        for line in self._lines:
            if line["type"] == "phase":
                flying = line["basePhase"] == "flying"
                if not flying and start is not None:
                    stretches.append((start, line_seconds(line)))
                    start = None
            elif line["type"] == "rc" and flying:
                centered = line["last"] == STICKS_AT_ZERO
                if centered and start is None:
                    start = line_seconds(line)
                elif not centered and start is not None:
                    stretches.append((start, line_seconds(line)))
                    start = None
        return stretches

    def before_takeoff(self) -> Stretch:
        """From the video's first frame to the takeoff command: the drone sits
        still with the video on, so the tracker should read no motion. Raises
        FlightLogError when the log has no takeoff."""
        for line in self._lines:
            if line["type"] == "phase" and line["basePhase"] == "takingoff":
                return Stretch(self.first_frame_s, line_seconds(line))
        raise FlightLogError("the log has no takeoff")
