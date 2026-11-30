"""Made-up camera pictures for the beacon tests: a dim, noisy room with dots
that blink at a chosen rate, the way the node's LEDs show in the Tello's
picture, and optionally a steady bright lamp."""

from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np

WIDTH, HEIGHT = 240, 180
# The Tello's own frame rate.
FPS = 30
# The room's gray level and how much camera noise sits on it.
BACKGROUND = 50
NOISE = 4.0
# The node's LEDs blink at 2 Hz: 250 ms on, 250 ms off.
BEACON_HZ = 2.0


@dataclass(frozen=True)
class Dot:
    """A round spot centred at x, y (pixels) that adds level to the room's
    brightness while on, blinking at hz (0: always on), shifted later in its
    cycle by phase_s seconds."""

    x: float
    y: float
    level: float = 150.0
    hz: float = BEACON_HZ
    radius: float = 2.5
    phase_s: float = 0.0

    def is_on(self, time_s: float) -> bool:
        """Whether the dot is lit at time_s: the first half of each cycle."""
        if self.hz == 0:
            return True
        return ((time_s + self.phase_s) * self.hz) % 1.0 < 0.5


def picture(
    time_s: float, dots: list[Dot], rng: np.random.Generator, colour: int | None = None
) -> np.ndarray:
    """The room at time_s with every lit dot drawn, plus noise, as gray bytes;
    with colour (0 blue, 1 green, 2 red), a blue, green, red picture where the
    dots light only that channel."""
    rows, cols = np.mgrid[0:HEIGHT, 0:WIDTH]
    lit = np.zeros((HEIGHT, WIDTH))
    for dot in dots:
        if dot.is_on(time_s):
            inside = (cols - dot.x) ** 2 + (rows - dot.y) ** 2 <= dot.radius**2
            lit[inside] += dot.level
    room = BACKGROUND + rng.normal(0.0, NOISE, (HEIGHT, WIDTH))
    if colour is None:
        return np.clip(room + lit, 0, 255).astype(np.uint8)
    image = np.repeat(room[:, :, None], 3, axis=2)
    image[:, :, colour] += lit
    return np.clip(image, 0, 255).astype(np.uint8)


def scene(
    seconds: float,
    dots: list[Dot],
    start_ms: int = 1_800_000_000_000,
    missing: tuple[float, float] | None = None,
    colour: int | None = None,
    seed: int = 1,
) -> Iterator[tuple[int, np.ndarray]]:
    """Yields (arrival time in ms, picture) at FPS for seconds. Frames whose
    time falls inside missing (start, end seconds) never arrive, like a gap
    in the relay's video."""
    rng = np.random.default_rng(seed)
    for index in range(round(seconds * FPS)):
        time_s = index / FPS
        if missing and missing[0] <= time_s < missing[1]:
            continue
        yield start_ms + round(time_s * 1000), picture(time_s, dots, rng, colour)


def centre_offset(x: float, y: float) -> tuple[float, float]:
    """How far x, y is from the picture's centre: + right, + down."""
    return x - (WIDTH - 1) / 2, y - (HEIGHT - 1) / 2
