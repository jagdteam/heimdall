"""Tests for the live tracker: frames in, signed shift datagrams out."""

import os
import subprocess
import sys

import av
import numpy as np
import pytest

from heimdall_drone.drift.live import LiveTracker
from heimdall_drone.drift.tracker_message import KEY_ENV, verify_datagram
from heimdall_drone.frames import Frame
from tests.test_picture_shift import moved, texture

KEY = bytes(range(32))
# The Tello's frame size; the tracker measures it at half size.
WIDTH, HEIGHT = 960, 720
START_S = 1_800_000_000.0


def frame_of(index: int, picture: np.ndarray, time_s: float) -> Frame:
    """A frame holding the grayscale picture."""
    return Frame(index, time_s, av.VideoFrame.from_ndarray(picture, format="gray"))


def test_a_known_shift_comes_out_in_full_frame_pixels():
    """A scene slid 6 px right and 4 px down per frame at full size is
    reported as that, though only the half-size picture is measured."""
    scene = texture(WIDTH, HEIGHT)
    now = [START_S]
    tracker = LiveTracker(KEY, clock=lambda: now[0])
    messages = []
    for index in range(4):
        picture = moved(scene, 6.0 * index, 4.0 * index)
        arrival = START_S + index / 30
        now[0] = arrival + 0.02
        data = tracker.datagram_for(frame_of(index, picture, arrival))
        messages.append(verify_datagram(data, KEY, int(now[0] * 1000)))
    assert [m["seq"] for m in messages] == [0, 1, 2, 3]
    assert messages[0]["ok"] is False
    assert (messages[0]["dx"], messages[0]["dy"]) == (0.0, 0.0)
    for message in messages[1:]:
        assert message["ok"] is True
        assert message["dx"] == pytest.approx(6.0, abs=0.5)
        assert message["dy"] == pytest.approx(4.0, abs=0.5)
    assert messages[2]["ts"] == round((START_S + 2 / 30) * 1000)
    assert messages[2]["sent"] == round((START_S + 2 / 30 + 0.02) * 1000)


def test_a_blank_frame_is_sent_as_not_ok():
    """When no shift can be read, ok is false and dx, dy are 0."""
    tracker = LiveTracker(KEY, clock=lambda: START_S)
    tracker.datagram_for(frame_of(0, texture(WIDTH, HEIGHT), START_S))
    blank = np.full((HEIGHT, WIDTH), 128, np.uint8)
    data = tracker.datagram_for(frame_of(1, blank, START_S + 0.03))
    message = verify_datagram(data, KEY, round(START_S * 1000))
    assert message["ok"] is False
    assert (message["dx"], message["dy"]) == (0.0, 0.0)


def run_module(args: list[str], environ: dict[str, str]) -> subprocess.CompletedProcess:
    """Runs the live tracker as a command with the given key setting and no other key."""
    env = {k: v for k, v in os.environ.items() if k != KEY_ENV} | environ
    return subprocess.run(
        [sys.executable, "-m", "heimdall_drone.drift.live", *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_it_refuses_to_start_without_a_key():
    """No key in the environment: exit 2 naming the variable."""
    result = run_module([], {})
    assert result.returncode == 2
    assert KEY_ENV in result.stderr


def test_it_refuses_a_short_key_and_never_prints_it():
    """A 30-byte key is refused and not echoed."""
    short = "A" * 40
    result = run_module([], {KEY_ENV: short})
    assert result.returncode == 2
    assert short not in result.stderr + result.stdout


@pytest.mark.parametrize(
    "args", [["--relay-port", "11111"], ["--gj-port", "8890"], ["--gj-port", "11112"]]
)
def test_it_refuses_the_tellos_ports_and_a_shared_port(args):
    """It never opens or sends to 8890 or 11111, and the relay and
    Gjallarhorn ports differ."""
    result = run_module(args, {KEY_ENV: "A" * 43})
    assert result.returncode == 2
    assert "port" in result.stderr
