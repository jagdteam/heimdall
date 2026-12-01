"""Tests for the room map's scale from the Tello's height: a map made at a known
scale gives that scale back, whichever way the map's axes point; too little
climb, a poor fit, or no time in the air is refused with the reason; and the
flight log's heights are read on the video's own clock."""

import json

import cv2
import numpy as np
import pytest

from heimdall_drone.slam.scale import (
    MIN_HEIGHT_RANGE_M,
    MIN_R2,
    Heights,
    TrackedPose,
    fit_scale,
    read_heights,
)

TRUE_SCALE = 2.5  # metres per map unit in these made-up flights


def flight(
    heights_m: np.ndarray,
    rotation: np.ndarray | None = None,
    map_id: int | None = 0,
    noise_m: float = 0.0,
    seed: int = 1,
) -> tuple[list[TrackedPose], Heights]:
    """A level camera that climbs through heights_m (one per 1/30 s frame)
    while drifting sideways, written in a map whose axes are turned by
    rotation and whose unit is 1 / TRUE_SCALE m, and the Tello heights the
    flight log would hold (10 a second, with noise_m of noise)."""
    rotation = np.eye(3) if rotation is None else rotation
    rng = np.random.default_rng(seed)
    times = np.arange(len(heights_m)) / 30
    poses = []
    for t, height in zip(times, heights_m, strict=True):
        # Camera axes x right, y down, z forward; up is -y.
        position = np.array([0.3 * np.sin(t), -height, 0.2 * t]) / TRUE_SCALE
        pose = np.eye(4)
        pose[:3, :3] = rotation
        pose[:3, 3] = rotation @ position
        poses.append(TrackedPose(float(t), pose, map_id))
    log_times = np.arange(0, times[-1] + 0.1, 0.1)
    log_heights = np.interp(log_times, times, heights_m) + rng.normal(0, noise_m, len(log_times))
    return poses, Heights(log_times, log_heights)


def climb(start_m: float, end_m: float, frames: int = 600) -> np.ndarray:
    """Heights rising evenly from start_m to end_m."""
    return np.linspace(start_m, end_m, frames)


def test_a_known_scale_is_found():
    """A climb from 0.2 m to 1.6 m with 3 cm of height noise: the scale comes
    back within 2%, with a good fit."""
    poses, heights = flight(climb(0.2, 1.6), noise_m=0.03)
    fit = fit_scale(poses, heights)
    assert fit.reason == ""
    assert fit.scale == pytest.approx(TRUE_SCALE, rel=0.02)
    assert fit.r2 > 0.95
    assert fit.points == 600
    assert fit.height_range_m == pytest.approx(1.4, abs=0.1)


def test_the_maps_own_axes_do_not_matter():
    """ORB-SLAM3's map is in its first camera's axes, which can point any
    way: the same flight in a map turned 40 degrees gives the same scale."""
    turned, _ = cv2.Rodrigues(np.array([0.4, -0.5, 0.3]))
    poses, heights = flight(climb(0.2, 1.6), rotation=turned, noise_m=0.03)
    assert fit_scale(poses, heights).scale == pytest.approx(TRUE_SCALE, rel=0.02)


def tilted_flight(pitch_deg: float) -> tuple[list[TrackedPose], Heights, np.ndarray]:
    """A camera pitched pitch_deg down that climbs straight up from 0.3 m to
    1.2 m, then flies 2 m forward at that height while drifting sideways, as
    a Tello takes off and then flies. The map is in the first camera's axes
    and starts at its position, 0.3 m up, as ORB-SLAM3's does. Also gives the
    true up direction in the map."""
    pitch = np.radians(pitch_deg)
    # Camera to world, world x right, y down, z forward: the camera's forward
    # (z) leans toward the world's down.
    camera = np.array(
        [[1, 0, 0], [0, np.cos(pitch), np.sin(pitch)], [0, -np.sin(pitch), np.cos(pitch)]]
    )
    times = np.arange(900) / 30
    heights = np.concatenate([climb(0.3, 1.2, 300), np.full(600, 1.2)])
    forward = np.concatenate([np.zeros(300), np.linspace(0, 2.0, 600)])
    poses = []
    start = np.array([0.0, -heights[0], 0.0])
    for t, height, ahead in zip(times, heights, forward, strict=True):
        world = np.array([0.3 * np.sin(t), -height, ahead])
        pose = np.eye(4)
        pose[:3, 3] = camera.T @ (world - start) / TRUE_SCALE
        poses.append(TrackedPose(float(t), pose, 0))
    log_times = np.arange(0, times[-1] + 0.1, 0.1)
    rng = np.random.default_rng(3)
    log_heights = np.interp(log_times, times, heights) + rng.normal(0, 0.02, len(log_times))
    return poses, Heights(log_times, log_heights), camera.T @ np.array([0.0, -1.0, 0.0])


def angle_deg(a: np.ndarray, b: np.ndarray) -> float:
    """The angle between two directions, in degrees."""
    cosine = a @ b / (np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.degrees(np.arccos(np.clip(cosine, -1, 1))))


def test_a_camera_that_looks_down_still_gives_the_scale():
    """The Tello's camera points about 12 degrees down, so its own axes mix
    forward flight into height. Up is found from the heights instead: the
    scale comes back within 2%, up within 1 degree, and the map's origin
    0.3 m above the floor, within 3 cm."""
    poses, heights, true_up = tilted_flight(12)
    fit = fit_scale(poses, heights)
    assert fit.reason == ""
    assert fit.scale == pytest.approx(TRUE_SCALE, rel=0.02)
    assert fit.r2 > 0.95
    assert angle_deg(fit.up, true_up) < 1
    assert fit.offset_m == pytest.approx(0.3, abs=0.03)


def test_a_climb_tied_to_forward_flight_falls_back_to_the_cameras_up():
    """When the climb and the forward flight happen together the whole time,
    the heights cannot tell up from forward; a level camera's own up is used,
    and the scale still comes back."""
    poses, heights = flight(climb(0.2, 1.6), noise_m=0.03)
    fit = fit_scale(poses, heights)
    assert fit.scale == pytest.approx(TRUE_SCALE, rel=0.02)
    assert angle_deg(fit.up, np.array([0.0, -1.0, 0.0])) < 1


def test_too_little_climb_is_refused():
    """0.3 m of climb is too little to tell scale from height noise."""
    poses, heights = flight(climb(1.0, 1.3), noise_m=0.01)
    fit = fit_scale(poses, heights)
    assert fit.scale is None
    assert f"under {MIN_HEIGHT_RANGE_M} m" in fit.reason


def test_a_poor_fit_is_refused():
    """Height noise as big as the climb: the fit explains too little."""
    poses, heights = flight(climb(0.2, 0.9), noise_m=0.4)
    fit = fit_scale(poses, heights)
    assert fit.scale is None
    assert f"under {MIN_R2}" in fit.reason


def test_frames_on_the_ground_are_not_used():
    """Height 0 is the Tello on the ground, where h says nothing: none in the air, no scale."""
    poses, heights = flight(np.zeros(300))
    fit = fit_scale(poses, heights)
    assert fit.scale is None
    assert "in the air" in fit.reason


def test_the_map_with_the_most_climb_is_used():
    """Two maps (tracking was lost between them, so the second has its own
    origin): the scale comes from the one that saw the bigger change of
    height, and says which."""
    poses, heights = flight(np.concatenate([np.full(300, 1.0), climb(0.2, 1.6)]))
    moved = []
    for index, tracked in enumerate(poses):
        pose = tracked.pose.copy()
        if index >= 300:
            pose[:3, 3] += 5.0
        moved.append(TrackedPose(tracked.time_s, pose, 0 if index < 300 else 1))
    fit = fit_scale(moved, heights)
    assert fit.map_id == 1
    assert fit.points == 600
    assert fit.scale == pytest.approx(TRUE_SCALE, rel=0.02)


def write_log(path, lines: list[dict]) -> None:
    """Writes a Gjallarhorn-style flight log, one JSON object a line."""
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))


def state(ms: int, h_cm: int) -> dict:
    """A state line as Gjallarhorn logs it, with the height in cm."""
    return {"ms": ms, "type": "state", "h": h_cm, "tof": 10, "pitch": 0, "roll": 0}


def first_frame(ms: int, file: str) -> dict:
    """The line Gjallarhorn writes when a video's first frame arrives."""
    return {"ms": ms, "type": "video-first-frame", "file": file}


def test_heights_are_read_in_metres_from_the_videos_first_frame(tmp_path):
    """Times count from the video's first frame, heights are in metres, and a
    line that is not JSON is skipped."""
    log = tmp_path / "flight.jsonl"
    write_log(log, [state(500, 0), first_frame(1000, "C:\\logs\\flight-1.mp4"), state(1100, 50)])
    with log.open("a") as stream:
        stream.write("not json\n")
    heights = read_heights(log, "A1.mp4")
    assert heights.times_s.tolist() == pytest.approx([-0.5, 0.1])
    assert heights.heights_m.tolist() == pytest.approx([0.0, 0.5])


def test_with_several_videos_the_one_named_like_the_recording_is_used(tmp_path):
    """Video on and off twice in one session: the first frame of the video
    with the recording's file name sets the clock, Windows path or not."""
    log = tmp_path / "flight.jsonl"
    write_log(
        log,
        [
            first_frame(1000, "C:\\logs\\flight-1.mp4"),
            first_frame(9000, "C:\\logs\\flight-1-2.mp4"),
            state(9500, 100),
        ],
    )
    assert read_heights(log, "flight-1-2.mp4").times_s.tolist() == pytest.approx([0.5])
    with pytest.raises(ValueError, match="2 videos"):
        read_heights(log, "renamed.mp4")


def test_a_log_with_no_video_or_no_heights_is_refused(tmp_path):
    """Without a first frame there is no clock; without state lines no heights."""
    log = tmp_path / "flight.jsonl"
    write_log(log, [state(500, 0)])
    with pytest.raises(ValueError, match="video-first-frame"):
        read_heights(log, "a.mp4")
    write_log(log, [first_frame(1000, "a.mp4")])
    with pytest.raises(ValueError, match="state"):
        read_heights(log, "a.mp4")
