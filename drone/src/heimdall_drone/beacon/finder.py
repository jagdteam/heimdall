"""Finds the node's beacon in the Tello's picture: its two LEDs (orange and
blue) blink together at 2 Hz, 250 ms on and 250 ms off. Pure: frames in, the
beacon's place out, no I/O.

The blink is the signal, since the Tello's compressed 960x720 video blurs
colour and shape. The finder keeps the last WINDOW_MS of frames and fits, at
every pixel, a 2 Hz wave (plus a constant) to that pixel's brightness over
time by least squares. A blinking LED fits well and with a big swing. A steady
lamp or window has no swing; a light blinking at another rate, or a single
flicker, fits badly. The pixels that pass are grouped into blobs, and the
beacon is the strongest pair of blobs that sit side by side and blink in phase,
or else the strongest single blob."""

import math
from collections import deque
from dataclasses import dataclass, replace
from itertools import combinations

import cv2
import numpy as np

# The LEDs' blink rate.
BLINK_HZ = 2.0
# How much video each answer is judged on: two whole blinks.
WINDOW_MS = 1000
# Too little video to judge a blink: fewer frames than this, or a shorter span.
MIN_FRAMES = 12
MIN_SPAN_MS = 750
# A pixel counts as blinking when its 2 Hz swing is at least this many gray
# levels (half the on/off difference, roughly) ...
MIN_SWING = 6.0
# ... the 2 Hz wave explains at least this share of its brightness changes
# (a clean on/off blink explains about 0.8; noise and other rates far less) ...
MIN_FIT = 0.5
# ... and its swing is at least this share of the strongest swing in the picture,
# which keeps each blob tight around its LED.
PEAK_SHARE = 0.25
# A blob bigger than this share of the picture is not an LED (a whole wall changing).
MAX_BLOB_SHARE = 0.01
# Only the strongest few blobs are paired up.
MAX_BLOBS = 8
# A pair is side by side when the line between them tilts at most this much ...
MAX_TILT_DEG = 35.0
# ... they blink at most this far apart in their cycle (360 is a whole blink) ...
MAX_PHASE_GAP_DEG = 60.0
# ... and they are at most this share of the picture's width apart.
MAX_PAIR_SHARE = 0.3


@dataclass(frozen=True)
class Blob:
    """A patch of blinking pixels: its swing-weighted centre x, y in pixels,
    its area in pixels, its strength (the sum of its pixels' swings), and its
    phase in radians (where in the 2 Hz cycle it is lit)."""

    x: float
    y: float
    area: int
    strength: float
    phase: float


@dataclass(frozen=True)
class Beacon:
    """The finder's answer for one frame. ok says the beacon was found. dx, dy
    are its centre's offset in pixels from the picture's centre (+ right,
    + down), 0 when not found. ds is the pixel distance between its two LEDs,
    1.0 when only one or none was found. blobs holds the one or two blobs used."""

    ok: bool
    dx: float
    dy: float
    ds: float
    blobs: tuple[Blob, ...] = ()

    def scaled(self, factor: float) -> "Beacon":
        """The same answer in a picture factor times bigger, such as the full
        frame when a shrunk one was searched. A lone-LED ds stays 1.0."""
        blobs = tuple(
            replace(b, x=(b.x + 0.5) * factor - 0.5, y=(b.y + 0.5) * factor - 0.5)
            for b in self.blobs
        )
        ds = self.ds * factor if len(self.blobs) == 2 else 1.0
        return Beacon(self.ok, self.dx * factor, self.dy * factor, ds, blobs)


NOT_FOUND = Beacon(False, 0.0, 0.0, 1.0)


class BlinkFit:
    """Running least-squares fit of brightness = c + a cos(wt) + b sin(wt),
    w for BLINK_HZ, at every pixel of the frames added and not yet removed.
    It keeps only per-pixel sums, so adding or dropping a frame costs one pass
    over the picture however many frames the window holds, and uneven frame
    times and gaps are fitted as they are."""

    def __init__(self, start_ms: int, shape: tuple[int, int]) -> None:
        """Starts empty, with wave times counted from start_ms and pictures of shape."""
        self._start_ms = start_ms
        # Per pixel: the sum of brightness, of its square, and of it times cos and sin.
        self._sums = np.zeros((4, *shape))
        # The same sums for the wave alone: count, cos, sin, cos^2, sin^2, cos*sin.
        self._basis = np.zeros(6)

    def _wave(self, time_ms: int) -> tuple[float, float]:
        """The 2 Hz wave's cos and sin at time_ms."""
        angle = 2.0 * math.pi * BLINK_HZ * (time_ms - self._start_ms) / 1000.0
        return math.cos(angle), math.sin(angle)

    def add(self, time_ms: int, bright: np.ndarray, sign: float = 1.0) -> None:
        """Adds a frame's brightness at time_ms to the sums (sign -1 removes it)."""
        cos, sin = self._wave(time_ms)
        self._sums[0] += sign * bright
        self._sums[1] += sign * np.square(bright, dtype=np.float64)
        self._sums[2] += (sign * cos) * bright
        self._sums[3] += (sign * sin) * bright
        self._basis += sign * np.array([1.0, cos, sin, cos * cos, sin * sin, cos * sin])

    def remove(self, time_ms: int, bright: np.ndarray) -> None:
        """Takes back a frame added at time_ms."""
        self.add(time_ms, bright, -1.0)

    def result(self) -> tuple[np.ndarray, ...] | None:
        """Per-pixel (swing, fit, a, b): the wave's amplitude in gray levels,
        the share of the pixel's variance it explains (0 to 1), and its cos and
        sin parts, which give its phase as atan2(b, a); None when the frame
        times cannot tell a 2 Hz wave from a constant (too few, or all at one
        point of the cycle)."""
        count, cos, sin, cc, ss, cs = self._basis
        # The centred wave's own sums of squares and cross product.
        cross = cs - cos * sin / count
        gram = np.array([[cc - cos * cos / count, cross], [cross, ss - sin * sin / count]])
        det = np.linalg.det(gram)
        if det < 1e-3 * count * count:
            return None
        total_b, total_b2, total_bc, total_bs = self._sums
        # The projections of each pixel's centred brightness on the centred wave.
        along_cos = total_bc - (cos / count) * total_b
        along_sin = total_bs - (sin / count) * total_b
        inverse = np.linalg.inv(gram)
        a = inverse[0, 0] * along_cos + inverse[0, 1] * along_sin
        b = inverse[1, 0] * along_cos + inverse[1, 1] * along_sin
        variance = total_b2 - total_b * total_b / count
        fit = (a * along_cos + b * along_sin) / np.maximum(variance, 1e-6)
        return np.sqrt(a * a + b * b), fit, a, b


class BeaconFinder:
    """Watches one camera's frames and says where the blinking beacon is. It
    holds the last WINDOW_MS of brightness pictures; a frame of another size,
    or older than the last, starts it over."""

    def __init__(self, window_ms: int = WINDOW_MS) -> None:
        """Starts with no frames. window_ms is how much video each answer uses."""
        self._window_ms = window_ms
        self._frames: deque[tuple[int, np.ndarray]] = deque()
        self._fit: BlinkFit | None = None
        # Every blob the last update found, strongest first, for debug drawing.
        self.candidates: tuple[Blob, ...] = ()

    def update(self, time_ms: int, image: np.ndarray) -> Beacon:
        """Adds a frame that arrived at time_ms (gray, or blue, green, red
        bytes) and returns where the beacon is, judged on the window ending
        with it."""
        bright = brightness(image)
        self.candidates = ()
        if self._frames:
            last_ms, last = self._frames[-1]
            if time_ms < last_ms or last.shape != bright.shape:
                self._frames.clear()
        if not self._frames:
            self._fit = BlinkFit(time_ms, bright.shape)
        self._frames.append((time_ms, bright))
        self._fit.add(time_ms, bright)
        while time_ms - self._frames[0][0] > self._window_ms:
            self._fit.remove(*self._frames.popleft())
        span_ms = time_ms - self._frames[0][0]
        if len(self._frames) < MIN_FRAMES or span_ms < MIN_SPAN_MS:
            return NOT_FOUND
        wave = self._fit.result()
        if wave is None:
            return NOT_FOUND
        self.candidates = find_blobs(*wave)
        height, width = bright.shape
        return choose_beacon(self.candidates, width, height)


def brightness(image: np.ndarray) -> np.ndarray:
    """Each pixel's brightness as float32: the gray level, or for a colour
    picture the brightest of blue, green and red, so a blue LED counts fully
    (it adds little to a gray level)."""
    if image.ndim == 3:
        # Two pairwise maxima are much quicker than max(axis=2) on interleaved bytes.
        image = np.maximum(np.maximum(image[:, :, 0], image[:, :, 1]), image[:, :, 2])
    return image.astype(np.float32)


def find_blobs(
    swing: np.ndarray, fit: np.ndarray, a: np.ndarray, b: np.ndarray
) -> tuple[Blob, ...]:
    """Groups the blinking pixels (strong, well-fitting swings) into blobs of
    touching pixels and returns up to MAX_BLOBS of them, strongest first. a and
    b are each pixel's wave parts; summed over a blob they give its phase, its
    pixels' phases averaged with their swings as weights."""
    mask = (swing >= MIN_SWING) & (fit >= MIN_FIT)
    if not mask.any():
        return ()
    mask &= swing >= PEAK_SHARE * swing[mask].max()
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    # Only the blinking pixels are summed, which keeps this quick.
    where = np.flatnonzero(mask)
    label, weight = labels.flat[where], swing.flat[where]
    rows, cols = np.divmod(where, swing.shape[1])

    def total(values: np.ndarray) -> np.ndarray:
        """The swing-weighted sum of values over each blob's pixels."""
        return np.bincount(label, weight * values, count)

    strength = np.bincount(label, weight, count)
    xs, ys = total(cols), total(rows)
    cos_sum = np.bincount(label, a.flat[where], count)
    sin_sum = np.bincount(label, b.flat[where], count)
    biggest = MAX_BLOB_SHARE * swing.size
    blobs = [
        Blob(
            float(xs[n] / strength[n]),
            float(ys[n] / strength[n]),
            int(stats[n, cv2.CC_STAT_AREA]),
            float(strength[n]),
            float(math.atan2(sin_sum[n], cos_sum[n])),
        )
        for n in range(1, count)  # label 0 is everything that is not blinking
        if stats[n, cv2.CC_STAT_AREA] <= biggest
    ]
    blobs.sort(key=lambda blob: blob.strength, reverse=True)
    return tuple(blobs[:MAX_BLOBS])


def pairs_up(a: Blob, b: Blob, width: int) -> bool:
    """Whether two blobs could be the node's two LEDs: side by side, not too
    far apart, and blinking in phase. A reflection sits below, so it fails the
    side-by-side test with the LED it copies."""
    across, down = abs(a.x - b.x), abs(a.y - b.y)
    if math.hypot(across, down) > MAX_PAIR_SHARE * width:
        return False
    if down > math.tan(math.radians(MAX_TILT_DEG)) * across:
        return False
    gap = abs((a.phase - b.phase + math.pi) % (2 * math.pi) - math.pi)
    return gap <= math.radians(MAX_PHASE_GAP_DEG)


def choose_beacon(blobs: tuple[Blob, ...], width: int, height: int) -> Beacon:
    """The beacon among the blobs: the pair that pairs up with the most
    strength between them (a dimmer reflection loses), its centre halfway
    between them; else the strongest blob alone; else not found."""
    pairs = [(a, b) for a, b in combinations(blobs, 2) if pairs_up(a, b, width)]
    if pairs:
        a, b = max(pairs, key=lambda pair: pair[0].strength + pair[1].strength)
        x, y, ds, chosen = (
            (a.x + b.x) / 2,
            (a.y + b.y) / 2,
            math.hypot(a.x - b.x, a.y - b.y),
            (a, b),
        )
    elif blobs:
        x, y, ds, chosen = blobs[0].x, blobs[0].y, 1.0, (blobs[0],)
    else:
        return NOT_FOUND
    return Beacon(True, x - (width - 1) / 2, y - (height - 1) / 2, float(ds), chosen)
