"""Tests for the camera calibration. A checkerboard is rendered the way a lens
with known barrel distortion would show it, from several board poses, so the
calibration has a known answer to recover. No camera, no network."""

import json
from dataclasses import replace
from functools import cache

import av
import cv2
import numpy as np
import pytest

from heimdall_drone import calibration, calibration_checks
from heimdall_drone.calibration import calibrate, calibrate_checked, find_corners
from heimdall_drone.camera_model import CalibrationError, CameraModel, Undistorter
from heimdall_drone.frames import Frame

WIDTH, HEIGHT = 640, 480
PATTERN = (9, 6)
SQUARE_MM = 25.0
# The camera the renders are made with: its matrix and a barrel distortion
# (negative k1) with a little tangential, as a real lens has.
FX, FY, CX, CY = 520.0, 515.0, 322.0, 238.0
DISTORTION = (-0.30, 0.10, 0.0005, -0.0004, 0.0)
CAMERA = np.array([[FX, 0, CX], [0, FY, CY], [0, 0, 1]])
SUPER = 2


@cache
def _rays() -> np.ndarray:
    """The ray through each sub-pixel of the distorted image, as (x, y, 1) in
    the ideal camera's units. Pixel i's centre is at i, as OpenCV counts."""
    xs = (np.arange(WIDTH * SUPER) + 0.5) / SUPER - 0.5
    ys = (np.arange(HEIGHT * SUPER) + 0.5) / SUPER - 0.5
    points = np.stack(np.meshgrid(xs, ys), -1).reshape(-1, 1, 2)
    criteria = (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 40, 1e-12)
    ideal = cv2.undistortPoints(points, CAMERA, np.array(DISTORTION), criteria=criteria)
    return np.hstack([ideal.reshape(-1, 2), np.ones((len(points), 1))])


def render(rvec: tuple[float, float, float], centre: tuple[float, float, float]) -> np.ndarray:
    """The distorted view of a 10 x 7 square checkerboard (a white margin
    around it, gray beyond) turned by rvec with its middle at centre, in mm."""
    rotation, _ = cv2.Rodrigues(np.array(rvec))
    middle = np.array([5 * SQUARE_MM, 3.5 * SQUARE_MM, 0.0])
    eye = -rotation.T @ (np.array(centre) - rotation @ middle)
    towards = _rays() @ rotation
    reach = -eye[2] / towards[:, 2]
    x, y = ((eye + reach[:, None] * towards)[:, :2] / SQUARE_MM).T
    column, row = np.floor(x), np.floor(y)
    black = (column + row) % 2 == 0
    on_board = (column >= 0) & (column < 10) & (row >= 0) & (row < 7)
    in_margin = (column >= -1) & (column < 11) & (row >= -1) & (row < 8)
    gray = np.where(on_board, np.where(black, 20.0, 235.0), np.where(in_margin, 235.0, 110.0))
    pooled = gray.reshape(HEIGHT, SUPER, WIDTH, SUPER).mean((1, 3)).astype(np.uint8)
    return cv2.cvtColor(pooled, cv2.COLOR_GRAY2BGR)


@cache
def views(tilt: float = 0.6, count: int = 14) -> tuple[np.ndarray, ...]:
    """Renders of the board from different turns and places, tilted up to tilt
    radians about each of its axes (0.6 is about 34 degrees)."""
    rng = np.random.default_rng(7)
    images = []
    for _ in range(count):
        rvec = (rng.uniform(-tilt, tilt), rng.uniform(-tilt, tilt), rng.uniform(-0.3, 0.3))
        centre = (rng.uniform(-60, 60), rng.uniform(-40, 40), rng.uniform(300, 420))
        images.append(render(rvec, centre))
    return tuple(images)


def to_frames(images) -> list[Frame]:
    """The images as frames, as a recording would give them."""
    return [
        Frame(index, index / 30, av.VideoFrame.from_ndarray(image, format="bgr24"))
        for index, image in enumerate(images)
    ]


def true_model(**changes) -> CameraModel:
    """The camera the renders are made with, as a model."""
    model = CameraModel(
        WIDTH,
        HEIGHT,
        tuple(tuple(float(value) for value in row) for row in CAMERA),
        DISTORTION,
        0.2,
        14,
        PATTERN,
        SQUARE_MM,
    )
    return replace(model, **changes)


def row_bend(image: np.ndarray) -> float:
    """The most any corner of the board's rows sits off the straight line
    fitted to its row, in pixels."""
    corners = find_corners(image, PATTERN)
    assert corners is not None
    rows = corners.reshape(PATTERN[1], PATTERN[0], 2)
    worst = 0.0
    for row in rows:
        vx, vy, x0, y0 = cv2.fitLine(row, cv2.DIST_L2, 0, 0.01, 0.01).ravel()
        offsets = (row[:, 0] - x0) * vy - (row[:, 1] - y0) * vx
        worst = max(worst, float(np.abs(offsets).max()))
    return worst


def test_the_board_is_found_with_its_inner_corners_or_not_at_all():
    corners = find_corners(views()[0], PATTERN)
    assert corners is not None and corners.shape == (54, 1, 2)
    assert find_corners(np.full((HEIGHT, WIDTH, 3), 128, np.uint8), PATTERN) is None


def test_calibrating_recovers_the_camera_the_views_were_made_with():
    model = calibrate(to_frames(views()), PATTERN, SQUARE_MM)
    matrix = np.array(model.camera_matrix)
    assert (model.width, model.height, model.views) == (WIDTH, HEIGHT, 14)
    assert (model.pattern, model.square_mm) == (PATTERN, SQUARE_MM)
    assert matrix[0, 0] == pytest.approx(FX, rel=0.03)
    assert matrix[1, 1] == pytest.approx(FY, rel=0.03)
    assert matrix[0, 2] == pytest.approx(CX, rel=0.03)
    assert matrix[1, 2] == pytest.approx(CY, rel=0.03)
    assert model.distortion[0] == pytest.approx(DISTORTION[0], abs=0.08)
    assert model.rms_px < 0.5


def test_a_well_filmed_board_passes_every_check():
    result = calibrate_checked(to_frames(views(tilt=0.8)), PATTERN, SQUARE_MM)
    assert result.checks.focal_spread < calibration_checks.MAX_FOCAL_SPREAD
    assert result.checks.tilted_views >= 2 * calibration_checks.MIN_TILTED_VIEWS
    assert result.problems() == []


def test_a_board_kept_face_on_fails_the_tilt_check_whatever_its_error():
    result = calibrate_checked(to_frames(views(tilt=0.1, count=20)), PATTERN, SQUARE_MM)
    assert result.model.rms_px < calibration_checks.GOOD_RMS_PX
    assert result.checks.tilted_views == 0 and result.checks.max_tilt_deg < 10
    assert any("tilted 30 degrees or more in only 0 views" in p for p in result.problems())


def test_a_board_kept_face_on_lets_the_focal_length_move_when_refitted():
    # About 1 degree of tilt: clean renders pin the focal length down from as little as
    # 0.1 rad, but a nearly flat board cannot, as C1 on 2026-11-24 could not.
    result = calibrate_checked(to_frames(views(tilt=0.02, count=20)), PATTERN, SQUARE_MM)
    assert result.checks.focal_spread > calibration_checks.MAX_FOCAL_SPREAD
    assert any("so the views do not pin it down" in p for p in result.problems())


def test_the_focal_length_is_refitted_on_alternate_views_and_each_half(monkeypatch):
    fitted = []
    real_fit = calibration._fit

    def recorded_fit(views, *rest):
        fitted.append([id(view) for view in views])
        return real_fit(views, *rest)

    monkeypatch.setattr(calibration, "_fit", recorded_fit)
    calibrate_checked(to_frames(views()), PATTERN, SQUARE_MM)
    every = fitted[0]
    assert len(every) == 14
    assert fitted[1:] == [every[0::2], every[1::2], every[:7], every[7:]]


def test_a_half_that_opencv_cannot_fit_fails_the_focal_check(monkeypatch):
    calls = []
    real = cv2.calibrateCamera

    def failing_on_a_half(*args, **kwargs):
        calls.append(1)
        if len(calls) == 3:
            raise cv2.error("degenerate views")
        return real(*args, **kwargs)

    monkeypatch.setattr(cv2, "calibrateCamera", failing_on_a_half)
    result = calibrate_checked(to_frames(views()), PATTERN, SQUARE_MM)
    assert result.problems() == [
        "OpenCV could not refit the camera on half the views, "
        "so the views do not pin the focal length down"
    ]


def test_views_that_opencv_cannot_fit_at_all_raise_a_calibration_error(monkeypatch):
    def failing(*args, **kwargs):
        raise cv2.error("degenerate views")

    monkeypatch.setattr(cv2, "calibrateCamera", failing)
    with pytest.raises(CalibrationError, match="OpenCV could not fit the camera to 14 views"):
        calibrate_checked(to_frames(views()), PATTERN, SQUARE_MM)


def test_a_focal_length_that_moves_on_half_the_views_is_refused():
    model = true_model()
    unstable = calibration_checks.Calibration(model, calibration_checks.Checks(0.4, 9, 40.0))
    assert [p for p in unstable.problems() if "moves 40% from the full fit" in p]
    assert len(unstable.problems()) == 1


def test_a_poor_error_alone_is_refused():
    poor = calibration_checks.Calibration(
        true_model(rms_px=0.8), calibration_checks.Checks(0.01, 9, 40.0)
    )
    assert poor.problems() == ["the reprojection error is 0.80 px, not under 0.5 px"]


def test_every_nth_frame_is_looked_at_and_near_duplicates_are_left_out(monkeypatch):
    looked_at = []
    real = calibration.find_corners
    monkeypatch.setattr(
        calibration,
        "find_corners",
        lambda image, pattern: looked_at.append(1) or real(image, pattern),
    )
    twice = [image for image in views() for _ in range(2)]
    model = calibrate(to_frames(twice), PATTERN, SQUARE_MM)
    assert (len(looked_at), model.views) == (28, 14)
    looked_at.clear()
    calibrate(to_frames(twice), PATTERN, SQUARE_MM, every=2)
    assert len(looked_at) == 14


def test_every_usable_view_is_used_by_default():
    """A clip with more than 40 usable views uses them all: picking a subset
    dropped the short tilted moments of a real clip (2026-11-30), so the fit
    lost exactly the views that pin the lens down."""
    images = views(count=46)
    usable = sum(find_corners(image, PATTERN) is not None for image in images)
    assert usable > 40
    model = calibrate(to_frames(images), PATTERN, SQUARE_MM)
    assert model.views == usable


def test_max_views_are_picked_evenly_from_the_whole_clip(monkeypatch):
    read = []
    fitted = []
    real_fit = calibration._fit

    def counted(frames):
        for frame in frames:
            read.append(frame.index)
            yield frame

    def recorded_fit(views, *rest):
        if not fitted:
            fitted.extend(views)
        return real_fit(views, *rest)

    monkeypatch.setattr(calibration, "_fit", recorded_fit)
    model = calibrate(counted(to_frames(views())), PATTERN, SQUARE_MM, max_views=11)
    every_view = [calibration.find_corners(image, PATTERN) for image in views()]
    picked = [next(i for i, c in enumerate(every_view) if np.array_equal(c, f)) for f in fitted]
    assert (model.views, len(read)) == (11, 14)
    assert picked == sorted(set(picked))
    assert (picked[0], picked[-1]) == (0, 13)
    assert max(b - a for a, b in zip(picked, picked[1:], strict=False)) <= 2


def test_too_few_views_says_how_many_were_found():
    with pytest.raises(CalibrationError, match=r"only 3 usable views .*of 5 frames.*10"):
        blank = np.full((HEIGHT, WIDTH, 3), 128, np.uint8)
        calibrate(to_frames([*views()[:3], blank, blank]), PATTERN, SQUARE_MM)


def test_frames_of_different_sizes_cannot_be_calibrated_together():
    small = cv2.resize(views()[1], (320, 240))
    with pytest.raises(CalibrationError, match="320x240.*640x480"):
        calibrate(to_frames([views()[0], small]), PATTERN, SQUARE_MM)


def test_undistorting_straightens_the_rows_of_the_board():
    distorted = render((0.2, -0.15, 0.1), (0.0, 0.0, 330.0))
    undistorted = Undistorter(true_model()).undistort(distorted)
    assert undistorted.shape == distorted.shape
    assert row_bend(distorted) > 1.0
    assert row_bend(undistorted) < 0.5


def test_a_frame_of_another_size_is_refused_by_the_undistorter():
    with pytest.raises(CalibrationError, match="320x240.*640x480"):
        Undistorter(true_model()).undistort(np.zeros((240, 320, 3), np.uint8))


def test_the_model_survives_json_exactly(tmp_path):
    model = true_model(rms_px=0.30791234567)
    text = model.to_json()
    assert CameraModel.from_json(text) == model
    keys = "width height camera_matrix distortion rms_px views pattern square_mm"
    assert list(json.loads(text)) == keys.split()
    assert json.loads(text)["camera_matrix"][0] == [FX, 0.0, CX]
    model.save(tmp_path / "camera" / "tello.json")
    assert CameraModel.load(tmp_path / "camera" / "tello.json") == model


def test_a_model_file_that_is_missing_keys_or_not_json_is_refused(tmp_path):
    partial = json.loads(true_model().to_json())
    del partial["distortion"], partial["rms_px"]
    with pytest.raises(CalibrationError, match="missing.*distortion.*rms_px"):
        CameraModel.from_json(json.dumps(partial))
    with pytest.raises(CalibrationError, match="not valid JSON"):
        CameraModel.from_json("{")
    with pytest.raises(CalibrationError, match="nothing.json"):
        CameraModel.load(tmp_path / "nothing.json")
