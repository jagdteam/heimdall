"""Tests for the camera calibration. A checkerboard is rendered the way a lens
with known barrel distortion would show it, from several board poses, so the
calibration has a known answer to recover. No camera, no network."""

import json
import re
from dataclasses import replace
from functools import cache
from pathlib import Path

import av
import cv2
import numpy as np
import pytest

from heimdall_drone import calibration
from heimdall_drone.calibration import (
    CalibrationError,
    CameraModel,
    Undistorter,
    calibrate,
    find_corners,
)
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
def views() -> tuple[np.ndarray, ...]:
    """Fourteen renders of the board from different tilts, turns and places."""
    rng = np.random.default_rng(7)
    images = []
    for _ in range(14):
        rvec = (rng.uniform(-0.45, 0.45), rng.uniform(-0.45, 0.45), rng.uniform(-0.3, 0.3))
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


def test_max_views_are_picked_evenly_from_the_whole_clip(monkeypatch):
    read = []
    fitted = []
    real_fit = calibration._fit

    def counted(frames):
        for frame in frames:
            read.append(frame.index)
            yield frame

    def recorded_fit(views, *rest):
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


def write_clip(path: Path, images) -> Path:
    """Writes images as the frames of an MP4 at path, kept sharp enough to find a board in."""
    with av.open(str(path), "w", format="mp4") as container:
        stream = container.add_stream("libx264", rate=30, options={"crf": "10", "preset": "fast"})
        stream.width, stream.height, stream.pix_fmt = WIDTH, HEIGHT, "yuv420p"
        for image in images:
            video = av.VideoFrame.from_ndarray(image, format="bgr24")
            container.mux(stream.encode(video))
        container.mux(stream.encode(None))
    return path


def options(**given: object) -> list[str]:
    """A command line for the board 9x6 and 25 mm, every frame, with the given
    options (name with _ for -) added or replacing these; None leaves one out."""
    chosen = {"file": "a.mp4", "pattern": "9x6", "square_mm": "25", "every": "1", "out": "m.json"}
    chosen.update(given)
    return [
        word
        for name, value in chosen.items()
        if value is not None
        for word in (f"--{name.replace('_', '-')}", str(value))
    ]


def test_the_command_line_calibrates_a_clip_and_writes_the_model(tmp_path, capsys):
    clip = write_clip(tmp_path / "board.mp4", views())
    out = tmp_path / "camera" / "tello.json"
    assert calibration.main(options(file=clip, out=out)) == 0
    line = capsys.readouterr().out.strip()
    match = re.fullmatch(
        rf"calibrated from (\d+) views of 14 frames, rms reprojection error ([\d.]+) px, "
        rf"wrote {re.escape(str(out))}",
        line,
    )
    assert match and int(match[1]) >= 10 and float(match[2]) < 0.5
    assert CameraModel.load(out).pattern == PATTERN


def test_a_poor_fit_warns_but_still_writes_the_model(tmp_path, monkeypatch, capsys, caplog):
    monkeypatch.setattr(calibration, "calibrate", lambda *args, **kwargs: true_model(rms_px=0.8))
    clip = write_clip(tmp_path / "board.mp4", views()[:1])
    out = tmp_path / "tello.json"
    assert calibration.main(options(file=clip, out=out)) == 0
    assert "rms reprojection error 0.80 px" in capsys.readouterr().out
    assert "0.5" in caplog.text and out.is_file()


def test_the_command_line_exits_1_when_there_are_too_few_views(tmp_path, capsys, caplog):
    clip = write_clip(tmp_path / "board.mp4", views()[:3])
    out = tmp_path / "tello.json"
    assert calibration.main(options(file=clip, out=out)) == 1
    assert "only 3 usable views" in caplog.text
    assert capsys.readouterr().out == "" and not out.exists()


def test_the_command_line_exits_1_for_a_clip_that_is_not_there(tmp_path, caplog):
    assert calibration.main(options(file=tmp_path / "no.mp4", out=tmp_path / "tello.json")) == 1
    assert "no.mp4" in caplog.text


@pytest.mark.parametrize(
    "given",
    [{"pattern": "9"}, {"square_mm": "-1"}, {"every": "0"}, {"square_mm": None}, {"out": None}],
)
def test_the_command_line_exits_2_on_bad_options(given):
    with pytest.raises(SystemExit) as stop:
        calibration.main(options(**given))
    assert stop.value.code == 2
    with pytest.raises(SystemExit) as stop:
        calibration.main(["--bogus"])
    assert stop.value.code == 2
