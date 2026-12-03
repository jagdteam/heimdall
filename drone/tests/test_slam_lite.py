"""Tests for the quick map: the motion between two views is recovered from
known geometry, turns are told apart from moves, and the command line saves a
Rerun file from a recording and refuses the Tello's ports."""

import sys

import cv2
import numpy as np
import pytest

from heimdall_drone.slam_lite.__main__ import main
from heimdall_drone.slam_lite.odometry import (
    MIN_PARALLAX_PX,
    Odometry,
    camera_matrix,
    estimate_motion,
    parallax,
    triangulate,
)
from tests.samples import write_mp4

K = camera_matrix()


def project(points: np.ndarray, rotation: np.ndarray, translation: np.ndarray) -> np.ndarray:
    """Pixel positions of world points seen by a camera with x_cam = R x + t."""
    cam = (rotation @ points.T).T + translation
    pixels = (K @ cam.T).T
    return (pixels[:, :2] / pixels[:, 2:]).astype(np.float64)


def scene(count: int = 300) -> np.ndarray:
    """Random points 3 to 8 units in front of the first camera."""
    rng = np.random.default_rng(7)
    return np.column_stack(
        [rng.uniform(-3, 3, count), rng.uniform(-2, 2, count), rng.uniform(3, 8, count)]
    )


def yaw(degrees: float) -> np.ndarray:
    """A rotation about the camera's vertical (y) axis."""
    r, _ = cv2.Rodrigues(np.array([0.0, np.radians(degrees), 0.0]))
    return r


def test_a_sideways_move_is_recovered_up_to_scale():
    """The camera moves 0.5 to its right: points move left, so t points to -x."""
    points = scene()
    before = project(points, np.eye(3), np.zeros(3))
    after = project(points, np.eye(3), np.array([-0.5, 0.0, 0.0]))
    motion = estimate_motion(before, after, K)
    assert motion is not None
    assert np.allclose(motion.rotation, np.eye(3), atol=1e-3)
    assert np.allclose(motion.translation, [-1.0, 0.0, 0.0], atol=0.02)
    assert parallax(before, after, K, motion.rotation) > MIN_PARALLAX_PX


def test_a_turn_in_place_has_no_parallax():
    """A pure yaw moves every corner, but none of it is parallax."""
    points = scene()
    before = project(points, np.eye(3), np.zeros(3))
    after = project(points, yaw(5), np.zeros(3))
    assert parallax(before, after, K, yaw(5)) < 0.01


def test_triangulated_points_land_where_they_were():
    """With the true motion's scale, triangulation gives back the scene."""
    points = scene()
    before = project(points, np.eye(3), np.zeros(3))
    after = project(points, np.eye(3), np.array([-0.5, 0.0, 0.0]))
    motion = estimate_motion(before, after, K)
    motion.translation = motion.translation * 0.5
    rebuilt = triangulate(before, after, K, motion)
    assert len(rebuilt) > 0.9 * len(points)
    assert np.allclose(np.sort(rebuilt[:, 2]), np.sort(points[motion.inliers][:, 2]), atol=0.05)


def test_too_few_corners_gives_no_motion():
    """Under the minimum the estimate is refused rather than guessed."""
    points = scene(10)
    before = project(points, np.eye(3), np.zeros(3))
    assert estimate_motion(before, before + 5.0, K) is None


def test_blank_frames_never_count_as_tracked():
    """A frame with nothing to track keeps the camera where it was."""
    odometry = Odometry()
    for _ in range(5):
        odometry.feed(np.zeros((720, 960), np.uint8))
    assert odometry.tracked_frames == 0
    assert np.allclose(odometry.pose, np.eye(4))


def test_the_command_line_saves_a_rerun_file_from_a_recording(tmp_path, capsys):
    """--file with --rrd writes the map to a file and prints a summary."""
    video = write_mp4(tmp_path / "flight.mp4", 20)
    saved = tmp_path / "map.rrd"
    assert main(["--file", str(video), "--rrd", str(saved)]) == 0
    assert saved.stat().st_size > 0
    assert "20 frames" in capsys.readouterr().out


@pytest.mark.parametrize("port", [11111, 8890])
def test_the_tellos_own_ports_are_refused(port, capsys):
    """Only Gjallarhorn opens the Tello's ports."""
    assert main(["--relay-port", str(port)]) == 2
    assert "Tello's own" in capsys.readouterr().err


def test_without_rrd_the_viewer_is_spawned_from_this_virtualenv(tmp_path, monkeypatch):
    """The viewer must be found next to this Python, so it opens even when the
    virtualenv is not activated and its folder is not on PATH."""
    import inspect
    from pathlib import Path

    import rerun as rr

    real = rr.spawn
    calls = []

    def checked_spawn(*args, **kwargs):
        """Fails like rerun would on a bad argument, and records the call."""
        inspect.signature(real).bind(*args, **kwargs)
        calls.append(kwargs)

    monkeypatch.setattr(rr, "spawn", checked_spawn)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    video = write_mp4(tmp_path / "flight.mp4", 5)
    assert main(["--file", str(video)]) == 0
    assert len(calls) == 1
    viewer = Path(calls[0]["executable_path"])
    assert viewer.parent == Path(sys.executable).parent
    assert viewer.name.startswith("rerun")


def test_live_a_frame_that_arrived_too_long_ago_is_skipped(tmp_path):
    """Live, frames older than the lag limit are skipped and counted, so a slow
    laptop keeps showing the drone now."""
    import rerun as rr

    from heimdall_drone.recording import read_recording
    from heimdall_drone.slam_lite.__main__ import run

    rr.init("test-lag")
    rr.save(tmp_path / "lag.rrd")
    frames = list(read_recording(write_mp4(tmp_path / "f.mp4", 10)))
    now = frames[-1].time_s
    odometry, skipped = run(frames, max_lag_s=0.1, clock=lambda: now)
    late = sum(1 for frame in frames if now - frame.time_s > 0.1)
    assert late > 0
    assert skipped == late
    assert odometry.frames == len(frames) - late


def test_from_a_recording_no_frame_is_skipped(tmp_path):
    """A recording has no lag: every frame is used however long it takes."""
    import rerun as rr

    from heimdall_drone.recording import read_recording
    from heimdall_drone.slam_lite.__main__ import run

    rr.init("test-file")
    rr.save(tmp_path / "file.rrd")
    frames = read_recording(write_mp4(tmp_path / "f.mp4", 10))
    odometry, skipped = run(frames, clock=lambda: 1e9)
    assert skipped == 0
    assert odometry.frames == 10
