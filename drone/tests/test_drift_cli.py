"""Tests for python -m heimdall_drone.drift: a recorded flight's MP4 and its
Gjallarhorn log in, how far the picture drifted in each hover out."""

import csv
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np
import pytest

from tests.flight_logs import entry, state, write_flight_log

WIDTH, HEIGHT, FPS, FRAMES = 320, 240, 30, 180
# The camera pans so the scene slides this many pixels left each frame.
PAN_PX = 2


def write_panning_mp4(path: Path) -> Path:
    """FRAMES frames of a textured scene sliding PAN_PX px left per frame, as
    a sideways drift looks, saved as H.264 in an MP4 the way Gjallarhorn saves one."""
    noise = np.random.default_rng(4).integers(0, 256, (HEIGHT, WIDTH + PAN_PX * FRAMES, 3))
    scene = cv2.GaussianBlur(noise.astype(np.uint8), (5, 5), 1.5)
    with av.open(str(path), "w", format="mp4") as container:
        stream = container.add_stream("libx264", rate=FPS, options={"crf": "18", "bf": "0"})
        stream.width, stream.height, stream.pix_fmt = WIDTH, HEIGHT, "yuv420p"
        for index in range(FRAMES):
            view = np.ascontiguousarray(scene[:, index * PAN_PX : index * PAN_PX + WIDTH])
            video = av.VideoFrame.from_ndarray(view, format="bgr24")
            video.pts, video.time_base = index, Fraction(1, FPS)
            container.mux(stream.encode(video))
        container.mux(stream.encode(None))
    return path


def write_hover_log(path: Path) -> Path:
    """A log for the MP4: video from 0 s, takeoff at 0.2 s, flying from 0.3 s,
    sticks at zero from 0.4 s, landing at 5.9 s, facing yaw 0 throughout."""
    lines = [entry(0.0, "video-first-frame", epochMs=1794869511000, width=WIDTH, height=HEIGHT)]
    lines += [state(tenth / 10, 0) for tenth in range(61)]
    lines += [entry(0.2, "phase", phase="takingoff", basePhase="takingoff")]
    lines += [entry(0.3, "phase", phase="flying", basePhase="flying")]
    lines += [entry(0.4, "rc", count=1, last="rc 0 0 0 0")]
    lines += [entry(5.9, "phase", phase="landing", basePhase="landing")]
    return write_flight_log(path, sorted(lines, key=lambda line: line["t"]))


def run(*args: str) -> subprocess.CompletedProcess:
    """Runs python -m heimdall_drone.drift with args and returns what it printed."""
    command = [sys.executable, "-m", "heimdall_drone.drift", *args]
    return subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)


@pytest.fixture(scope="module")
def flight(tmp_path_factory) -> tuple[Path, Path]:
    """One made-up flight's log and MP4, shared by the tests below."""
    folder = tmp_path_factory.mktemp("flight")
    return write_hover_log(folder / "f.jsonl"), write_panning_mp4(folder / "f.mp4")


def test_a_hover_reads_the_drift_the_camera_saw(flight):
    """The hover runs from 1.4 s (a second after the sticks centered) to 5.9 s:
    135 frames at 2 px left each, so the picture drifted about 270 px left."""
    result = run(str(flight[0]), str(flight[1]))
    assert result.returncode == 0, result.stderr
    hover = next(line for line in result.stdout.splitlines() if line.startswith("hover"))
    drift = float(re.search(r"drift dx ([-+.\d]+) px", hover).group(1))
    assert drift == pytest.approx(-PAN_PX * 135, rel=0.05)


def test_every_frame_can_be_written_out(flight, tmp_path):
    """--frames writes one row per frame after the first, with its time,
    slide, yaw, and the slide left once the turn is taken out."""
    out = tmp_path / "frames.csv"
    result = run(str(flight[0]), str(flight[1]), "--frames", str(out))
    assert result.returncode == 0, result.stderr
    with out.open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == FRAMES - 1
    assert list(rows[0]) == ["time_s", "dx_px", "dy_px", "yaw_deg", "drift_dx_px"]
    assert np.median([float(row["dx_px"]) for row in rows]) == pytest.approx(-PAN_PX, abs=0.1)


def test_a_missing_recording_exits_1_and_says_which(flight, tmp_path):
    """A recording that is not there exits 1 with its name on stderr."""
    result = run(str(flight[0]), str(tmp_path / "gone.mp4"))
    assert result.returncode == 1
    assert "gone.mp4" in result.stderr
