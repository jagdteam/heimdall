"""Two easy-to-read views of one depth map, for people rather than the code:

1. warning_overlay: the camera picture with anything under 1 m tinted red
   and 1 to 2 m tinted amber, like a car's parking sensor; a strip across
   the top for each slice (red blocked, green open); and an arrow for the
   suggested turn.
2. top_down: the room seen from above, the drone at the bottom, the points
   the camera sees at about the drone's own height placed at their estimated
   distance and direction, the slices as wedges, 1 m and 2 m rings, and the
   suggested heading.

Both show the drone's height above the floor from its downward sensor, with
a warning to climb when it is under 0.5 m.

The top-down view needs the camera's focal length to turn a pixel and its
distance into a position. No trusted Tello calibration exists yet, so it uses
Giuseppi's rough 920 px at 960 x 720, and the lens is not undistorted:
positions are approximate, good for seeing what happens, not for measuring.
"""

import math

import numpy as np
from PIL import Image, ImageDraw

from heimdall_drone.depth.keepout import KeepOut, Reading, Settings, Turn, slice_columns

NEAR_M, CAUTION_M = 1.0, 2.0  # the keep-out distances: anything, and people
RED, AMBER = np.array([235, 40, 40]), np.array([255, 170, 0])
GREEN, BLUE = (40, 190, 70), (30, 110, 255)
STATE_COLOURS = {KeepOut.UNKNOWN: "gray", KeepOut.CLEAR: GREEN, KeepOut.KEEP_OUT: "red"}

# The top-down map: 4 m ahead and 2 m to each side, drawn at this many pixels a metre.
MAP_PX = 720
RANGE_M = 4.0
PX_PER_M = (MAP_PX - 100) / RANGE_M
DRONE = (MAP_PX // 2, MAP_PX - 60)  # above the status bar along the bottom


def depth_at(image: Image.Image, depth: np.ndarray) -> np.ndarray:
    """The depth map resized to the camera picture's size, one distance per pixel."""
    resized = Image.fromarray(depth.astype(np.float32), mode="F").resize(image.size)
    return np.asarray(resized)


def draw_arrow(draw: ImageDraw.ImageDraw, start, end, colour, width: int, head: int) -> None:
    """An arrow from start to end: a shaft that stops where the pointed head
    begins, and a filled triangle head whose tip is exactly at end."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    if length < 1:
        return
    ux, uy = dx / length, dy / length  # along the arrow
    px, py = -uy, ux  # across it
    neck = (end[0] - ux * head, end[1] - uy * head)
    draw.line((start, neck), fill=colour, width=width)
    half = head * 0.6
    draw.polygon(
        [
            end,
            (neck[0] + px * half, neck[1] + py * half),
            (neck[0] - px * half, neck[1] - py * half),
        ],
        fill=colour,
    )


def turn_text(turn: Turn | None) -> str:
    """The suggested turn in words."""
    if turn is None:
        return "nothing open in view"
    if turn.degrees == 0:
        return f"keep heading: open {turn.open_m:.1f} m"
    side = "right" if turn.degrees > 0 else "left"
    return f"turn {abs(turn.degrees):.0f} deg {side}: open {turn.open_m:.1f} m"


def height_text(tof_cm: int | None, climb_m: float | None) -> tuple[str, tuple]:
    """The drone's height above the floor in words, and its colour."""
    if tof_cm is None:
        return "height: no sensor reading", (200, 200, 200)
    if climb_m is not None:
        return f"TOO LOW {tof_cm / 100:.2f} m: climb {climb_m:.2f} m", (235, 40, 40)
    return f"height above floor {tof_cm / 100:.2f} m", (255, 255, 255)


def warning_overlay(
    image: Image.Image,
    depth: np.ndarray,
    settings: Settings,
    reading: Reading,
    turn: Turn | None,
    height: tuple[str, tuple],
) -> Image.Image:
    """The camera picture tinted red under 1 m and amber from 1 to 2 m, a
    strip per slice along the top (red blocked, green open), an arrow for the
    suggested turn, the drone's height, and a small legend."""
    pixels = np.asarray(image.convert("RGB"), dtype=np.float32)
    if not reading.collapsed:
        near = depth_at(image, depth) * settings.scale
        caution = (near >= NEAR_M) & (near < CAUTION_M)
        for mask, colour, strength in ((near < NEAR_M, RED, 0.5), (caution, AMBER, 0.3)):
            pixels[mask] = pixels[mask] * (1 - strength) + colour * strength
    out = Image.fromarray(pixels.astype(np.uint8))
    draw = ImageDraw.Draw(out)
    w, h = out.size
    for k in range(settings.slices):
        left, right = slice_columns(w, k, settings.slices)
        blocked = reading.blocked[k] if reading.blocked and not reading.collapsed else None
        colour = "gray" if blocked is None else ("red" if blocked else GREEN)
        draw.rectangle((left + 2, 0, right - 2, 16), fill=colour)
        draw.line((left, 16, left, h), fill=(255, 255, 255), width=1)
    if turn is not None and not reading.collapsed:
        angle = math.radians(turn.degrees)
        base = (w / 2, h - 90)
        tip = (base[0] + 120 * math.sin(angle), base[1] - 120 * math.cos(angle))
        draw_arrow(draw, base, tip, BLUE, width=10, head=34)
    draw.rectangle((0, h - 40, w, h), fill="black")
    draw.text((10, h - 32), turn_text(turn), fill=BLUE, font_size=20)
    draw.text((w / 2 + 20, h - 32), height[0], fill=height[1], font_size=20)
    draw.rectangle((10, h - 108, 200, h - 50), fill="black")
    draw.rectangle((18, h - 100, 34, h - 86), fill=tuple(RED))
    draw.text((42, h - 102), "under 1 m", fill="white", font_size=16)
    draw.rectangle((18, h - 76, 34, h - 62), fill=tuple(AMBER))
    draw.text((42, h - 78), "1 to 2 m", fill="white", font_size=16)
    return out


def to_map(x_m: float, z_m: float) -> tuple[float, float]:
    """A point x metres to the side and z metres ahead, as map pixels."""
    return DRONE[0] + x_m * PX_PER_M, DRONE[1] - z_m * PX_PER_M


def ray(degrees: float, length_m: float = RANGE_M) -> tuple[float, float]:
    """The map point length_m away from the drone in the given direction."""
    angle = math.radians(degrees)
    return to_map(length_m * math.sin(angle), length_m * math.cos(angle))


def draw_slices(draw: ImageDraw.ImageDraw, reading: Reading, settings: Settings) -> None:
    """Each slice as a wedge from the drone, shaded light red when blocked."""
    edges = [
        math.degrees(math.atan((k / settings.slices - 0.5) / settings.focal_frac))
        for k in range(settings.slices + 1)
    ]
    for k in range(settings.slices):
        if reading.blocked and reading.blocked[k] and not reading.collapsed:
            draw.polygon([DRONE, ray(edges[k]), ray(edges[k + 1])], fill=(255, 215, 215))
    for edge in edges:
        draw.line((DRONE, ray(edge)), fill=(200, 200, 200), width=1)


def draw_points(out: Image.Image, image: Image.Image, depth: np.ndarray, settings: Settings):
    """Every 4th pixel of the picture's middle band, about the drone's own
    height, placed by direction and distance in its own colour."""
    w, h = image.size
    focal = settings.focal_frac * w
    near = depth_at(image, depth) * settings.scale
    colours = np.asarray(image.convert("RGB"))
    r, c = np.meshgrid(np.arange(h // 4, 3 * h // 4, 4), np.arange(0, w, 4), indexing="ij")
    z = near[r, c]
    x = (c - w / 2) * z / focal
    px, py = DRONE[0] + x * PX_PER_M, DRONE[1] - z * PX_PER_M
    inside = np.isfinite(z) & (px >= 0) & (px < MAP_PX - 2) & (py >= 0) & (py < MAP_PX - 2)
    canvas = np.asarray(out).copy()
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            rows, cols = py[inside].astype(int) + dy, px[inside].astype(int) + dx
            canvas[rows, cols] = colours[r[inside], c[inside]]
    return Image.fromarray(canvas)


def draw_captions(draw: ImageDraw.ImageDraw) -> None:
    """The map's title and key along its top, and the warning that positions
    are approximate until the camera is calibrated."""
    draw.text((12, 10), "seen from above (drone at the bottom)", fill="black", font_size=18)
    key = "blue: suggested heading; red wedges: blocked slices"
    draw.text((12, 32), key, fill=(90, 90, 90), font_size=14)
    rough = "positions approximate: rough focal length, no calibration"
    draw.text((12, 50), rough, fill="gray", font_size=14)


def top_down(
    image: Image.Image,
    depth: np.ndarray,
    settings: Settings,
    state,
    reading: Reading,
    turn: Turn | None,
    height: tuple[str, tuple],
) -> Image.Image:
    """The room from above: slices as wedges (blocked ones shaded), the points
    at the drone's height, 1 m and 2 m rings, and the suggested heading."""
    out = Image.new("RGB", (MAP_PX, MAP_PX), (245, 245, 242))
    draw_slices(ImageDraw.Draw(out), reading, settings)
    if not reading.collapsed:
        out = draw_points(out, image, depth, settings)
    draw = ImageDraw.Draw(out)
    for radius_m, colour in ((CAUTION_M, (255, 170, 0)), (NEAR_M, (235, 40, 40))):
        r = radius_m * PX_PER_M
        draw.ellipse(
            (DRONE[0] - r, DRONE[1] - r, DRONE[0] + r, DRONE[1] + r), outline=colour, width=3
        )
        draw.text((DRONE[0] + 6, DRONE[1] - r - 22), f"{radius_m:.0f} m", fill=colour, font_size=18)
    if reading.collapsed:
        draw.text((150, MAP_PX // 2), "model collapsed: frame skipped", fill="gray", font_size=24)
    elif turn is not None:
        draw_arrow(draw, DRONE, ray(turn.degrees, min(turn.open_m, RANGE_M)), BLUE, 7, 26)
    draw.polygon(
        [(DRONE[0], DRONE[1] - 16), (DRONE[0] - 12, DRONE[1] + 8), (DRONE[0] + 12, DRONE[1] + 8)],
        fill="black",
    )
    draw_captions(draw)
    draw.rectangle((0, MAP_PX - 40, MAP_PX, MAP_PX), fill="black")
    draw.text((12, MAP_PX - 32), height[0], fill=height[1], font_size=20)
    draw.text(
        (MAP_PX - 200, MAP_PX - 32),
        f"signal: {state.upper()}",
        fill=STATE_COLOURS[state],
        font_size=20,
    )
    return out


def side_by_side(
    image: Image.Image,
    depth: np.ndarray,
    settings: Settings,
    label: tuple[str, tuple | str],
    shown: tuple[KeepOut, Reading, Turn | None],
    height: tuple[str, tuple],
) -> Image.Image:
    """The whole picture for one frame: label, a status line in its colour, on
    top; below it the camera with its warning colours beside the top-down map."""
    state, reading, turn = shown
    left = warning_overlay(image, depth, settings, reading, turn, height)
    right = top_down(image, depth, settings, state, reading, turn, height)
    out = Image.new("RGB", (left.width + right.width, max(left.height, right.height) + 40), "black")
    out.paste(left, (0, 40))
    out.paste(right, (left.width, 40 + (left.height - right.height) // 2))
    ImageDraw.Draw(out).text((12, 8), label[0], fill=label[1], font_size=22)
    return out
