"""The keep-out signal (HMDL-94, decision 0007 step 7): from each depth map of
the Tello's front camera, and YOLO's person boxes for the same frame, is
anything too close, and which way is open?

The whole frame counts, split into vertical slices like a radar sweep, each
judged on its own so a small box is not lost in the whole picture: anything
under 1 m, or a person under 2 m, in any slice raises keep out. The most
central open slice is the suggested turn. Separately, the Tello's downward
sensor says how far to climb when it is under 0.5 m above the floor.

Shown only: the drone does nothing with any of it. Later (steps 8 and 9) a
fresh CLEAR is what lets Scan and Go home move forward, so the signal leans
to caution: it starts UNKNOWN, one bad frame cannot clear it, and old depth
is UNKNOWN. A turn suggestion only ever turns in place: the camera cannot
see beside or behind the drone, so it never suggests sliding sideways.
"""

import math
from collections import deque
from dataclasses import dataclass
from enum import StrEnum

import numpy as np


class KeepOut(StrEnum):
    """What the signal says about the way ahead."""

    UNKNOWN = "unknown"
    CLEAR = "clear"
    KEEP_OUT = "keep_out"


@dataclass(frozen=True)
class Box:
    """A person YOLO found, as fractions of the frame's width and height (0 to 1),
    so it lines up with a depth map of any size."""

    left: float
    top: float
    right: float
    bottom: float


@dataclass(frozen=True)
class Settings:
    """The signal's numbers, from decision 0007, Giuseppi's review notes, and Andrew."""

    object_m: float = 1.0  # anything nearer than this raises keep out
    person_m: float = 2.0  # a person nearer than this raises keep out
    floor_m: float = 0.5  # under this above the floor, the drone should climb
    slices: int = 7  # vertical slices across the frame, judged one by one
    percentile: float = 5.0  # low percentile, not the minimum: noise can't fake an obstacle
    min_readable: float = 0.5  # share of pixels that must have a depth for a reading to count
    scale: float = 1.0  # fixes the model's constant error on the Tello's lens (step 5)
    focal_frac: float = 920 / 960  # rough focal length over picture width, until calibration
    raise_after: int = 2  # flagged frames among the last raise_window that raise keep out
    raise_window: int = 3
    clear_after: int = 5  # clear frames in a row before the signal says clear
    stale_after_ms: int = 500  # depth older than this says nothing about now
    # A collapsed frame: the model squashed the whole picture into a flat sheet
    # near the lens (seen on 1 frame in 20 with the Small model, 2026-11-30).
    collapse_spread_m: float = 0.35  # whole-frame p95 minus p5 under this...
    collapse_near_m: float = 0.6  # ...with the whole-frame median under this


@dataclass(frozen=True)
class Reading:
    """One frame's nearest distances in metres: anything, in each slice and
    over all; people over all (None with none in view); and which slices are
    blocked. Unreadable when under half the slices had enough depth; collapsed
    when the model squashed the whole frame flat and near."""

    object_m: float | None
    person_m: float | None
    readable: bool
    slices_m: tuple[float | None, ...] = ()
    blocked: tuple[bool, ...] = ()
    collapsed: bool = False


@dataclass(frozen=True)
class Turn:
    """A suggested turn in place: degrees, positive to the right (clockwise, as
    the Tello's cw command), and how far that way is open, in metres."""

    degrees: float
    open_m: float


def slice_columns(width: int, k: int, slices: int) -> tuple[int, int]:
    """The first and one-past-last column of slice k of a frame width wide."""
    return width * k // slices, width * (k + 1) // slices


def pixels(depth: np.ndarray, box: Box) -> np.ndarray:
    """The depth map's pixels inside a box given as fractions of the frame."""
    rows, cols = depth.shape
    top, bottom = int(rows * box.top), int(np.ceil(rows * box.bottom))
    left, right = int(cols * box.left), int(np.ceil(cols * box.right))
    return depth[top:bottom, left:right]


def overlap(a: Box, b: Box) -> Box | None:
    """The part of box a inside box b, or None when they do not meet."""
    left, top = max(a.left, b.left), max(a.top, b.top)
    right, bottom = min(a.right, b.right), min(a.bottom, b.bottom)
    return Box(left, top, right, bottom) if left < right and top < bottom else None


def nearest_m(values: np.ndarray, settings: Settings) -> float | None:
    """The low-percentile distance of the readable values, scaled, or None
    when under min_readable of them are readable (NaN, infinite, or not above
    zero), so an area that is mostly garbage is never judged on what is left."""
    good = values[np.isfinite(values) & (values > 0)]
    if good.size == 0 or good.size < settings.min_readable * values.size:
        return None
    return float(np.percentile(good, settings.percentile)) * settings.scale


def slice_box(k: int, width: int, settings: Settings) -> Box:
    """Slice k, top to bottom, as a box of fractions of the frame."""
    start, end = slice_columns(width, k, settings.slices)
    return Box(start / width, 0.0, end / width, 1.0)


def person_near_m(depth: np.ndarray, people: tuple[Box, ...], area: Box, settings: Settings):
    """The nearest person whose box reaches into area, measured on the part
    of their box inside it, or None with none there."""
    nearest = None
    for person in people:
        part = overlap(person, area)
        distance = None if part is None else nearest_m(pixels(depth, part), settings)
        if distance is not None and (nearest is None or distance < nearest):
            nearest = distance
    return nearest


def measure(depth: np.ndarray, people: tuple[Box, ...], settings: Settings) -> Reading:
    """One frame's reading, slice by slice: each slice's nearest thing, and
    whether it is blocked (nothing readable, anything under object_m, or a
    person under person_m there)."""
    width = depth.shape[1]
    slices_m, blocked = [], []
    for k in range(settings.slices):
        area = slice_box(k, width, settings)
        object_m = nearest_m(pixels(depth, area), settings)
        person_m = person_near_m(depth, people, area, settings)
        slices_m.append(object_m)
        blocked.append(
            object_m is None
            or object_m < settings.object_m
            or (person_m is not None and person_m < settings.person_m)
        )
    readable = [m for m in slices_m if m is not None]
    enough = 2 * len(readable) >= settings.slices
    return Reading(
        object_m=min(readable) if enough else None,
        person_m=person_near_m(depth, people, Box(0.0, 0.0, 1.0, 1.0), settings),
        readable=enough,
        slices_m=tuple(slices_m),
        blocked=tuple(blocked),
        collapsed=is_collapsed(depth, settings),
    )


def slice_degrees(k: int, settings: Settings) -> float:
    """The direction of slice k's centre from straight ahead, positive to the
    right, from the rough focal length."""
    offset = (k + 0.5) / settings.slices - 0.5
    return round(math.degrees(math.atan(offset / settings.focal_frac)), 1)


def suggest_turn(reading: Reading, settings: Settings) -> Turn | None:
    """The smallest turn that faces an open slice, with how far it is open,
    or None when every slice in view is blocked: the camera cannot see beside
    or behind the drone, so it never guesses past the edge of the picture."""
    by_turn = sorted(range(settings.slices), key=lambda k: abs(slice_degrees(k, settings)))
    for k in by_turn:
        if reading.blocked and not reading.blocked[k]:
            return Turn(slice_degrees(k, settings), reading.slices_m[k])
    return None


def climb_needed_m(tof_cm: int | None, settings: Settings) -> float | None:
    """How far the drone should climb, from its downward sensor's distance to
    the floor in cm, or None when it is high enough or there is no reading.
    The camera cannot see below the drone, so the floor rule uses this sensor."""
    if tof_cm is None or tof_cm / 100 >= settings.floor_m:
        return None
    return round(settings.floor_m - tof_cm / 100, 2)


def is_collapsed(depth: np.ndarray, settings: Settings) -> bool:
    """True when the whole depth map is flat and near: the model's failure,
    not a room. A real wall close enough to fill the view looks the same, and
    is handled safely too: with only such frames the signal goes UNKNOWN."""
    good = depth[np.isfinite(depth) & (depth > 0)] * settings.scale
    if good.size == 0:
        return False
    low, middle, high = np.percentile(good, [5, 50, 95])
    return high - low < settings.collapse_spread_m and middle < settings.collapse_near_m


def why_flagged(reading: Reading, settings: Settings) -> str | None:
    """Why a reading is too close, for the floor view, or None when it is clear.
    An unreadable reading is flagged: no depth is never taken as clear."""
    if not reading.readable:
        return "no readable depth"
    if reading.person_m is not None and reading.person_m < settings.person_m:
        return f"person at {reading.person_m:.2f} m"
    if reading.object_m < settings.object_m:
        return f"object at {reading.object_m:.2f} m"
    return None


class KeepOutSignal:
    """The keep-out signal over time: raised by a few flagged frames close
    together, cleared only by several clear frames in a row, and UNKNOWN
    before the first frames and whenever the newest depth is stale."""

    def __init__(self, settings: Settings) -> None:
        """Starts UNKNOWN, with no frames seen."""
        self._settings = settings
        self._recent: deque[bool] = deque(maxlen=settings.raise_window)
        self._clear_run = 0
        self._state = KeepOut.UNKNOWN
        self._reason: str | None = None
        self._last_ms: int | None = None
        self.last_reading: Reading | None = None

    def take(self, depth: np.ndarray, people: tuple[Box, ...], at_ms: int) -> Reading:
        """Takes one frame's depth map and person boxes, taken at at_ms, and
        returns its reading. A collapsed frame carries no information, so it is
        skipped: it neither raises nor clears, and the newest depth stays the
        last real one, so only collapses for over 0.5 s make the signal UNKNOWN."""
        reading = measure(depth, people, self._settings)
        if reading.collapsed:
            return reading
        self.last_reading = reading
        reason = why_flagged(reading, self._settings)
        self._recent.append(reason is not None)
        self._last_ms = at_ms
        if reason is not None:
            self._clear_run = 0
            self._reason = reason
            if sum(self._recent) >= self._settings.raise_after:
                self._state = KeepOut.KEEP_OUT
        else:
            self._clear_run += 1
            if self._clear_run >= self._settings.clear_after:
                self._state = KeepOut.CLEAR
        return reading

    def state(self, now_ms: int) -> KeepOut:
        """What the signal says at now_ms: UNKNOWN when its newest depth is older
        than stale_after_ms, since an old CLEAR says nothing about now."""
        if self._last_ms is None or now_ms - self._last_ms > self._settings.stale_after_ms:
            return KeepOut.UNKNOWN
        return self._state

    def reason(self) -> str | None:
        """Why keep out was last flagged, such as "object at 0.70 m", or None."""
        return self._reason if self._state is KeepOut.KEEP_OUT else None

    def turn(self) -> Turn | None:
        """The suggested turn from the newest real frame, or None."""
        if self.last_reading is None:
            return None
        return suggest_turn(self.last_reading, self._settings)
