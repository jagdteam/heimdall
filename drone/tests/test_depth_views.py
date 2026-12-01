"""Tests for the pictures a person watches: the camera with warning colours,
the top-down map, the suggested-turn arrow, and the status text."""

import numpy as np
from PIL import Image, ImageDraw

from heimdall_drone.depth.keepout import KeepOut, Settings, Turn, measure
from heimdall_drone.depth.views import (
    MAP_PX,
    draw_arrow,
    height_text,
    side_by_side,
    top_down,
    turn_text,
    warning_overlay,
)

WIDTH, HEIGHT = 320, 240
GRAY = (128, 128, 128)


def camera() -> Image.Image:
    """A flat gray camera picture."""
    return Image.new("RGB", (WIDTH, HEIGHT), GRAY)


def near_left(distance_m: float) -> np.ndarray:
    """A depth map 3 m away everywhere but its left quarter, at distance_m."""
    depth = np.full((60, 80), 3.0, dtype=np.float32)
    depth[:, :20] = distance_m
    return depth


def test_anything_under_1_m_is_tinted_red_and_far_is_left_alone():
    """Under 1 m turns red; the open room keeps its own colour."""
    depth = near_left(0.5)
    reading = measure(depth, (), Settings())
    out = warning_overlay(camera(), depth, Settings(), reading, None, ("", "white"))
    red, green, _ = out.getpixel((10, HEIGHT // 2))
    assert out.size == (WIDTH, HEIGHT) and red > 150 and green < 120
    assert out.getpixel((WIDTH * 3 // 4, HEIGHT // 2)) == GRAY


def test_1_to_2_m_is_tinted_amber():
    """Between 1 and 2 m is amber: more red and green than blue."""
    depth = near_left(1.5)
    reading = measure(depth, (), Settings())
    out = warning_overlay(camera(), depth, Settings(), reading, None, ("", "white"))
    red, green, blue = out.getpixel((10, HEIGHT // 2))
    assert red > green > blue and blue < 110


def test_the_arrow_ends_in_a_point_at_its_tip():
    """The head is a filled triangle whose tip is the end point, wider than the shaft."""
    out = Image.new("RGB", (100, 100), "white")
    draw_arrow(ImageDraw.Draw(out), (50, 90), (50, 10), (0, 0, 255), width=4, head=20)
    assert out.getpixel((50, 12)) == (0, 0, 255)
    assert out.getpixel((56, 28)) == (0, 0, 255)  # head, wider than the shaft
    assert out.getpixel((56, 60)) == (255, 255, 255)  # beside the shaft


def test_the_map_is_square_and_the_whole_picture_holds_both_views():
    """The top-down map is MAP_PX square; side by side, both fit with a status line."""
    depth = near_left(0.5)
    reading = measure(depth, (), Settings())
    shown = (KeepOut.KEEP_OUT, reading, Turn(8.5, 3.0))
    assert top_down(camera(), depth, Settings(), *shown, ("", "white")).size == (MAP_PX, MAP_PX)
    whole = side_by_side(camera(), depth, Settings(), ("t=0", "red"), shown, ("", "white"))
    assert whole.size == (WIDTH + MAP_PX, max(HEIGHT, MAP_PX) + 40)


def test_the_turn_and_height_read_as_words():
    """Turns read left or right in whole degrees; too low says how far to climb."""
    assert turn_text(Turn(8.5, 3.0)) == "turn 8 deg right: open 3.0 m"
    assert turn_text(Turn(-17.0, 2.0)) == "turn 17 deg left: open 2.0 m"
    assert turn_text(Turn(0.0, 3.0)) == "keep heading: open 3.0 m"
    assert turn_text(None) == "nothing open in view"
    assert height_text(30, 0.2)[0] == "TOO LOW 0.30 m: climb 0.20 m"
    assert height_text(None, None)[0] == "height: no sensor reading"
