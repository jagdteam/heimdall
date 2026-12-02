"""The drone's height above the floor from its downward sensor (the Tello's
tof, in cm), read from a Gjallarhorn flight log (.jsonl) and lined up with
the recording, so each video frame gets the height nearest it in time.

The camera cannot see below the drone, so the floor rule (keepout.climb_needed_m)
takes its height from here.
"""

import json
from pathlib import Path

import numpy as np


class Heights:
    """Every tof in a flight log with its time, lined up with the video by the
    log's first line that marks a first video frame (a type or event naming
    "first"), or, with none, by the log's first drone state."""

    def __init__(self, log: Path | None) -> None:
        """Reads every drone state's time and tof; with no log, knows no heights."""
        self._times: list[int] = []
        self._tofs: list[int] = []
        self.start_ms: int | None = None
        self.lined_up_by_state = False
        if log is not None:
            self._read(log)

    def _read(self, log: Path) -> None:
        """Takes the times and tofs out of each line, and where the video starts."""
        for line in log.read_text().splitlines():
            entry = json.loads(line)
            kind = f"{entry.get('type', '')} {entry.get('event', '')}"
            if self.start_ms is None and "first" in kind:
                self.start_ms = entry["ms"]
            if entry.get("type") == "state" and "tof" in entry:
                self._times.append(entry["ms"])
                self._tofs.append(entry["tof"])
        if self.start_ms is None and self._times:
            self.start_ms = self._times[0]
            self.lined_up_by_state = True

    def at(self, clip_ms: int) -> int | None:
        """The tof, in cm, of the drone state nearest clip_ms into the video,
        or None with no states."""
        if not self._times or self.start_ms is None:
            return None
        want = self.start_ms + clip_ms
        k = int(np.searchsorted(self._times, want))
        near = [i for i in (k - 1, k) if 0 <= i < len(self._times)]
        return self._tofs[min(near, key=lambda i: abs(self._times[i] - want))]
