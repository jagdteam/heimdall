"""The ORB-SLAM3 runner's stdout protocol: JSON lines, one per frame with the
camera pose, and one map of points every 15 frames, each naming the map it
belongs to (ORB-SLAM3 starts a new map when it loses tracking for good). Also
the counts the bridge keeps, which become its summary line."""

import json
import threading
from dataclasses import dataclass, field

import numpy as np

# A camera pose is a row-major 4x4 matrix, so 16 numbers.
POSE_VALUES = 16
# The tracking state that counts as good in the summary.
OK_STATE = "OK"


@dataclass(frozen=True)
class FrameResult:
    """What the runner says about one frame: its index, the time it gave it,
    its tracking state (OK, LOST, NOT_INITIALIZED...), the camera-to-world
    4x4 pose, or None when it has none, and the id of the map that pose is in
    (None from a runner that does not say)."""

    index: int
    time_s: float
    state: str
    pose: np.ndarray | None
    map_id: int | None = None


@dataclass(frozen=True)
class MapPoints:
    """The runner's map as of frame index: an n x 3 array of world points,
    and the id of that map (None from a runner that does not say)."""

    index: int
    points: np.ndarray
    map_id: int | None = None


def map_id_of(data: dict) -> int | None:
    """The optional map id of a runner line, or None when absent or null."""
    value = data.get("map")
    return None if value is None else int(value)


def parse_line(line: str) -> FrameResult | MapPoints:
    """Reads one runner stdout line. Raises ValueError, saying what is wrong,
    for anything that is not a frame line or a map line, so the reader can log
    it and go on."""
    try:
        data = json.loads(line)
    except json.JSONDecodeError as error:
        raise ValueError(f"not JSON: {error}") from error
    if not isinstance(data, dict) or "i" not in data:
        raise ValueError("not an object with an i")
    try:
        index = int(data["i"])
        if "points" in data:
            points = np.array(data["points"], dtype=float).reshape(-1, 3)
            return MapPoints(index, points, map_id_of(data))
        pose = data["pose"]
        matrix = None if pose is None else np.array(pose, dtype=float)
        if matrix is not None and matrix.shape != (POSE_VALUES,):
            raise ValueError(f"a pose has {POSE_VALUES} numbers, not {matrix.size}")
        return FrameResult(
            index,
            float(data["t"]),
            str(data["state"]),
            None if matrix is None else matrix.reshape(4, 4),
            map_id_of(data),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"missing or wrong field: {error!r}") from error


@dataclass
class SlamStats:
    """What a run did: frames written to the runner, frames dropped because it
    was slow, frame results read back (and how many were OK), lines that were
    not the protocol, the size of the latest map, how many times the map id
    changed (each one a new map after tracking was lost), and the time of the
    first OK frame (None if it never tracked)."""

    frames_sent: int = 0
    frames_dropped: int = 0
    results: int = 0
    ok: int = 0
    bad_lines: int = 0
    last_map_points: int = 0
    new_maps: int = 0
    first_ok_s: float | None = None
    _map_id: int | None = field(default=None, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add_result(self, result: FrameResult) -> bool:
        """Counts one frame result, whether it was OK, and whether it is in a
        map other than the one before. Returns True only for the first OK
        frame of the run, so the moment the map locks on can be announced once."""
        with self._lock:
            self.results += 1
            self.ok += result.state == OK_STATE
            if result.map_id is not None:
                if self._map_id is not None and result.map_id != self._map_id:
                    self.new_maps += 1
                self._map_id = result.map_id
            if result.state == OK_STATE and self.first_ok_s is None:
                self.first_ok_s = result.time_s
                return True
            return False

    def summary(self) -> str:
        """The run in one line: frames sent and dropped, the share of results
        that were OK, the points in the last map, the new maps, and when the
        map first locked on."""
        share = 100 * self.ok / self.results if self.results else 0.0
        if self.first_ok_s is None:
            locked = "never locked"
        else:
            locked = f"first locked at {self.first_ok_s:.1f} s"
        return (
            f"{self.frames_sent} frames sent, {self.frames_dropped} dropped, "
            f"{share:.1f}% of {self.results} results OK, "
            f"{self.last_map_points} points in the last map, "
            f"{self.new_maps} new map{'' if self.new_maps == 1 else 's'}, {locked}"
        )
