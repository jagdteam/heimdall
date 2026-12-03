"""The room map's scale in metres, from the Tello's own height. One camera
gives ORB-SLAM3 the map's shape but not its size, so its unit is arbitrary.
In flight the Tello reports its height above takeoff (h, in cm, about 10 times
a second, in Gjallarhorn's flight log). Fitting the tracked camera's height in
the map to that height gives metres per map unit.

The map's up direction is fitted too: it is the direction in the map along
which the camera's position best follows the Tello's height. The camera's own
axes are not up: the Tello's camera points about 12 degrees down (11 and 13 on
the two 2026-11-30 flights), so taking its y axis as down mixes forward flight
into height, and those flights' fits were refused. When the climb and the
horizontal flight happened together the whole time, the heights cannot tell
up from forward, and the fitted up leans far from the camera's; past
MAX_UP_TILT_DEG the camera's own up is used instead. Only frames in the air
count (h above 0): on the ground h says nothing. A fit needs at least
MIN_HEIGHT_RANGE_M of climb and an R squared of at least MIN_R2, otherwise it
is refused with the reason."""

import json
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

import numpy as np

# Less climb than this is too close to the Tello's 10 cm height steps and noise.
MIN_HEIGHT_RANGE_M = 0.5
# The map's height must explain at least this share of the Tello's.
MIN_R2 = 0.8
# Fewer tracked frames in the air than this is not a fit.
MIN_POINTS = 30
# The camera is fixed to the Tello and looks ahead, about 12 degrees down, and
# the body leans at most about 15 degrees more while flying. A fitted up further
# than this from the camera's own up came from a climb tied to forward flight.
MAX_UP_TILT_DEG = 30.0


@dataclass(frozen=True)
class Heights:
    """The Tello's height over time: seconds from the video's first frame,
    and metres above takeoff."""

    times_s: np.ndarray
    heights_m: np.ndarray


@dataclass(frozen=True)
class TrackedPose:
    """One tracked frame: its time in seconds from the video's first frame,
    the camera-to-world 4x4 pose, and the map it is in."""

    time_s: float
    pose: np.ndarray
    map_id: int | None


@dataclass(frozen=True)
class ScaleFit:
    """A scale fit: metres per map unit, or None when refused (reason says
    why, and is empty when accepted), its R squared, the frames used, the
    map they are in, the climb they cover, the map's up direction, and the
    Tello's height at the map's origin."""

    scale: float | None
    r2: float
    points: int
    map_id: int | None
    height_range_m: float
    reason: str
    up: np.ndarray | None = None
    # The Tello's height above the floor at the map's origin, in metres: a map
    # point p is scale * (p . up) + offset_m above the floor.
    offset_m: float = 0.0


def file_name(path: str) -> str:
    """The last part of a path written on Windows or anywhere else."""
    return PureWindowsPath(path).name


def read_heights(log_path: Path, video_name: str) -> Heights:
    """Reads the Tello's heights from a Gjallarhorn flight log, timed from
    the first frame of the video. With several videos in one log, the one
    whose file has video_name's name is used. Raises ValueError, saying why,
    when there is no video, the video cannot be told, or there are no heights."""
    starts: list[tuple[str, float]] = []
    states: list[tuple[float, float]] = []
    with Path(log_path).open(encoding="utf-8") as stream:
        for line in stream:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            if entry.get("type") == "video-first-frame":
                starts.append((file_name(str(entry.get("file", ""))), float(entry["ms"])))
            elif entry.get("type") == "state" and "h" in entry:
                states.append((float(entry["ms"]), float(entry["h"]) / 100))
    if not starts:
        raise ValueError(f"{log_path}: no video-first-frame line, so no clock for the video")
    if len(starts) == 1:
        start_ms = starts[0][1]
    else:
        named = [ms for name, ms in starts if name == file_name(video_name)]
        if len(named) != 1:
            names = ", ".join(name for name, _ in starts)
            raise ValueError(
                f"{log_path}: {len(starts)} videos ({names}) and none is named "
                f"{file_name(video_name)}; rename the recording back to its Gjallarhorn name"
            )
        start_ms = named[0]
    if not states:
        raise ValueError(f"{log_path}: no state lines, so no heights")
    times = np.array([ms for ms, _ in states])
    return Heights((times - start_ms) / 1000, np.array([h for _, h in states]))


def refused(reason: str, points: int = 0, map_id=None, height_range_m: float = 0.0) -> ScaleFit:
    """A fit that gives no scale, and why."""
    return ScaleFit(None, 0.0, points, map_id, height_range_m, reason)


def fit_scale(poses: list[TrackedPose], heights: Heights) -> ScaleFit:
    """Fits metres per map unit from the tracked poses and the Tello's heights.
    Poses from several maps are fitted per map; the map whose tracked frames
    in the air cover the most climb is used."""
    groups: dict[int | None, list[tuple[np.ndarray, float]]] = {}
    first, last = heights.times_s.min(), heights.times_s.max()
    for tracked in poses:
        if not first <= tracked.time_s <= last:
            continue
        height = float(np.interp(tracked.time_s, heights.times_s, heights.heights_m))
        if height > 0:
            groups.setdefault(tracked.map_id, []).append((tracked.pose, height))
    usable = {map_id: group for map_id, group in groups.items() if len(group) >= MIN_POINTS}
    if not usable:
        most = max((len(group) for group in groups.values()), default=0)
        return refused(f"{most} tracked frames in the air, fewer than {MIN_POINTS}", most)

    def climb(group: list[tuple[np.ndarray, float]]) -> float:
        """The height range a group's frames cover."""
        values = [height for _, height in group]
        return max(values) - min(values)

    map_id = max(usable, key=lambda key: (climb(usable[key]), len(usable[key])))
    group = usable[map_id]
    poses_used = np.array([pose for pose, _ in group])
    tello = np.array([height for _, height in group])
    climbed = float(tello.max() - tello.min())
    if climbed < MIN_HEIGHT_RANGE_M:
        return refused(
            f"the tracked frames climb {climbed:.2f} m, under {MIN_HEIGHT_RANGE_M} m",
            len(group),
            map_id,
            climbed,
        )
    positions = poses_used[:, :3, 3]
    up = map_up(positions, tello, -poses_used[:, :3, 1].mean(axis=0))
    in_map = positions @ up
    design = np.column_stack([in_map, np.ones_like(in_map)])
    (scale, offset), *_ = np.linalg.lstsq(design, tello, rcond=None)
    residual = tello - design @ np.array([scale, offset])
    r2 = 1 - float((residual**2).sum()) / float(((tello - tello.mean()) ** 2).sum())
    if r2 < MIN_R2:
        reason = (
            f"the map's height explains too little of the Tello's (R² {r2:.2f}, under {MIN_R2})"
        )
        return ScaleFit(None, r2, len(group), map_id, climbed, reason)
    if scale <= 0:
        return ScaleFit(None, r2, len(group), map_id, climbed, "the map's up is the Tello's down")
    return ScaleFit(float(scale), r2, len(group), map_id, climbed, "", up, float(offset))


def map_up(positions: np.ndarray, tello: np.ndarray, camera_up: np.ndarray) -> np.ndarray:
    """The map's up as a unit vector: the direction along which the camera's
    positions best follow the Tello's heights (a least squares fit of height
    to position), or camera_up when that leans more than MAX_UP_TILT_DEG from
    it or the heights follow no direction at all."""
    camera_up = camera_up / np.linalg.norm(camera_up)
    design = np.column_stack([positions, np.ones(len(positions))])
    solution, *_ = np.linalg.lstsq(design, tello, rcond=None)
    slope = solution[:3]
    size = float(np.linalg.norm(slope))
    if size == 0:
        return camera_up
    up = slope / size
    tilt = float(np.degrees(np.arccos(np.clip(up @ camera_up, -1.0, 1.0))))
    return up if tilt <= MAX_UP_TILT_DEG else camera_up
