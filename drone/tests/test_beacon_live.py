"""Tests for the live beacon finder: relay frames in, signed datagrams out that
Gjallarhorn's tracker listener accepts, carrying where the beacon is."""

import base64
import json
import os
import socket
import subprocess
import sys
import time

import av
import cv2
import pytest

from heimdall_drone.beacon.live import BeaconTracker, parse_args
from heimdall_drone.drift.tracker_message import (
    FIELDS,
    KEY_ENV,
    SCALE_FIELD,
    verify_datagram,
)
from heimdall_drone.frames import Frame
from tests.beacon_scenes import Dot, centre_offset, scene
from tests.test_relay import free_port

KEY = bytes(range(32))
# The Tello's frame size: four times the test scenes' 240 x 180.
WIDTH, HEIGHT = 960, 720
START_MS = 1_800_000_000_000


def tello_frames(seconds: float, dots: list[Dot]) -> list[Frame]:
    """A scene blown up to the Tello's frame size, as blue, green, red frames
    timed by arrival on the wall clock."""
    frames = []
    for index, (time_ms, gray) in enumerate(scene(seconds, dots, start_ms=START_MS)):
        big = cv2.resize(gray, (WIDTH, HEIGHT), interpolation=cv2.INTER_NEAREST)
        bgr = cv2.cvtColor(big, cv2.COLOR_GRAY2BGR)
        frames.append(Frame(index, time_ms / 1000, av.VideoFrame.from_ndarray(bgr, format="bgr24")))
    return frames


def messages(frames: list[Frame]) -> list[dict]:
    """Each frame's datagram, verified as Gjallarhorn verifies it, 20 ms after arrival."""
    now = [0.0]
    tracker = BeaconTracker(KEY, clock=lambda: now[0])
    bodies = []
    for frame in frames:
        now[0] = frame.time_s + 0.02
        datagram = tracker.datagram_for(frame)
        bodies.append(verify_datagram(datagram, KEY, round(now[0] * 1000)))
    return bodies


def test_the_beacon_comes_out_in_full_frame_pixels_and_verifies():
    """The two LEDs, 48 px apart at full size, are reported with the centre
    halfway between them and the board's size (a disc as big as both dots,
    84 px each at full size, is 29 px across), though a half-size picture is
    searched."""
    bodies = messages(tello_frames(1.5, [Dot(110, 110), Dot(122, 110)]))
    last = bodies[-1]
    dx, dy = centre_offset(116, 110)
    assert last["ok"] is True
    assert last["dx"] == pytest.approx(4 * dx, abs=2.0)
    assert last["dy"] == pytest.approx(4 * dy, abs=2.0)
    assert last["ds"] == pytest.approx(29.25, abs=1.0)
    assert [body["seq"] for body in bodies] == list(range(len(bodies)))
    assert last["ts"] == round(START_MS + 1000 * (len(bodies) - 1) / 30)


def test_before_the_beacon_is_found_it_sends_ok_false_with_zeros_and_ds_1():
    """The first frames cannot judge a blink yet."""
    first = messages(tello_frames(0.1, [Dot(110, 110), Dot(122, 110)]))[0]
    assert (first["ok"], first["dx"], first["dy"], first["ds"]) == (False, 0.0, 0.0, 1.0)


def test_the_body_is_exactly_the_tracker_fields_then_ds():
    """The envelope matches the drift tracker's, so Gjallarhorn's listener takes it."""
    tracker = BeaconTracker(KEY, clock=lambda: START_MS / 1000)
    datagram = tracker.datagram_for(tello_frames(0.1, [])[0])
    body = json.loads(datagram.rsplit(b".", 1)[0])
    assert list(body) == [*FIELDS, SCALE_FIELD]
    assert b" " not in datagram


def run_module(args: list[str], environ: dict[str, str]) -> subprocess.CompletedProcess:
    """Runs the live finder as a command with the given key setting and no other key."""
    env = {k: v for k, v in os.environ.items() if k != KEY_ENV} | environ
    return subprocess.run(
        [sys.executable, "-m", "heimdall_drone.beacon.live", *args],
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


@pytest.mark.parametrize(
    "args", [["--relay-port", "11111"], ["--gj-port", "8890"], ["--gj-port", "11117"]]
)
def test_it_refuses_the_tellos_ports_and_a_shared_port(args):
    """It never opens or sends to 8890 or 11111, and its two ports differ."""
    result = run_module(args, {KEY_ENV: "A" * 43})
    assert result.returncode == 2
    assert "port" in result.stderr


def test_the_default_ports_are_the_tee_and_gjallarhorn():
    """It reads the tee's copy on 11117 and sends to Gjallarhorn on 11114."""
    args = parse_args([])
    assert (args.relay_port, args.gj_port, args.record) == (11117, 11114, None)


def h264_of(frames: list[Frame]) -> list[bytes]:
    """The frames encoded as the Tello's raw H.264 (no B-frames, a keyframe
    every 10), one bytes object per frame."""
    codec = av.CodecContext.create("libx264", "w")
    codec.width, codec.height, codec.pix_fmt = WIDTH, HEIGHT, "yuv420p"
    codec.framerate = 30
    codec.options = {"preset": "ultrafast", "tune": "zerolatency", "g": "10", "bf": "0"}
    pieces = []
    for index, frame in enumerate(frames):
        video = frame.video.reformat(format="yuv420p")
        video.pts = index
        pieces.append(b"".join(bytes(packet) for packet in codec.encode(video)))
    return pieces


def test_the_running_command_sends_signed_beacon_messages_from_relayed_video():
    """End to end: H.264 sent to the relay port at 30 fps comes back to the
    Gjallarhorn port as datagrams that verify, the later ones with the beacon."""
    gj = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    gj.bind(("127.0.0.1", 0))
    gj.settimeout(10.0)
    relay_port = free_port()
    key_text = base64.urlsafe_b64encode(KEY).rstrip(b"=").decode()
    env = {k: v for k, v in os.environ.items() if k != KEY_ENV} | {KEY_ENV: key_text}
    args = ["--relay-port", str(relay_port), "--gj-port", str(gj.getsockname()[1])]
    command = [sys.executable, "-m", "heimdall_drone.beacon.live", *args]
    process = subprocess.Popen(command, env=env, stderr=subprocess.PIPE, text=True)
    try:
        # It logs this line once its port is open, so no video is sent too early.
        while "waiting for video" not in process.stderr.readline():
            assert process.poll() is None, "the command stopped before listening"
        pieces = h264_of(tello_frames(2.0, [Dot(110, 110), Dot(122, 110)]))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            # Frame i goes out at begin + i/30 by the clock. A fixed sleep after
            # each frame let every late wake-up add up (a busy Mac sent about
            # 23 fps), which slows the 2 Hz blink until the finder rejects it.
            begin = time.perf_counter()
            for index, piece in enumerate(pieces):
                time.sleep(max(0.0, begin + index / 30 - time.perf_counter()))
                for start in range(0, len(piece), 1460):
                    sender.sendto(piece[start : start + 1460], ("127.0.0.1", relay_port))
        bodies = []
        while len(bodies) < 40:
            data = gj.recv(65535)
            bodies.append(verify_datagram(data, KEY, round(time.time() * 1000), max_age_ms=10_000))
    finally:
        process.terminate()
        process.communicate(timeout=10)
        gj.close()
    assert bodies[-1]["ok"] is True
    assert bodies[-1]["ds"] == pytest.approx(29.25, abs=4.0)
