"""Tests for the undistort check: one PNG with a frame as it came and as it is
once the lens's bending is taken out, so a person can see straight lines are
straight. A tiny made-up clip and model, no camera."""

import cv2
import pytest

from heimdall_drone import undistort
from heimdall_drone.calibration import CameraModel
from tests.samples import HEIGHT, WIDTH, write_mp4

FRAMES = 5


def model(width: int = WIDTH, height: int = HEIGHT) -> CameraModel:
    """A camera model for a width x height image, with some barrel distortion."""
    matrix = ((100.0, 0.0, width / 2), (0.0, 100.0, height / 2), (0.0, 0.0, 1.0))
    return CameraModel(width, height, matrix, (-0.3, 0.1, 0.0, 0.0, 0.0), 0.2, 12, (9, 6), 25.0)


def options(tmp_path, **given: object) -> list[str]:
    """A command line for a clip and a model made in tmp_path, with the given
    options (name with _ for -) added or replacing these; None leaves one out."""
    write_mp4(tmp_path / "clip.mp4", FRAMES)
    model().save(tmp_path / "tello.json")
    chosen = {
        "file": tmp_path / "clip.mp4",
        "model": tmp_path / "tello.json",
        "out": tmp_path / "check.png",
    }
    chosen.update(given)
    return [
        word
        for name, value in chosen.items()
        if value is not None
        for word in (f"--{name.replace('_', '-')}", str(value))
    ]


def test_the_png_holds_the_frame_and_its_correction_side_by_side(tmp_path, capsys):
    argv = options(tmp_path, frame=3)
    assert undistort.main(argv) == 0
    image = cv2.imread(str(tmp_path / "check.png"))
    assert image.shape == (HEIGHT, 2 * WIDTH + undistort.DIVIDER_PX, 3)
    out = capsys.readouterr().out.strip()
    assert out == f"frame 3 of clip.mp4, {WIDTH}x{HEIGHT}, saved {tmp_path / 'check.png'}"


def test_the_divider_separates_the_two_halves(tmp_path):
    assert undistort.main(options(tmp_path)) == 0
    image = cv2.imread(str(tmp_path / "check.png"))
    divider = image[:, WIDTH : WIDTH + undistort.DIVIDER_PX]
    assert (divider == undistort.DIVIDER_BGR).all()


def test_the_frame_defaults_to_the_first_and_its_folder_is_made(tmp_path, capsys):
    out = tmp_path / "checks" / "first.png"
    assert undistort.main(options(tmp_path, out=out)) == 0
    assert out.is_file() and capsys.readouterr().out.startswith("frame 0 of clip.mp4")


def test_the_last_frame_can_be_checked(tmp_path):
    assert undistort.main(options(tmp_path, frame=FRAMES - 1)) == 0


def test_a_frame_past_the_end_exits_1(tmp_path, caplog, capsys):
    assert undistort.main(options(tmp_path, frame=FRAMES)) == 1
    assert f"frame {FRAMES} is past the end" in caplog.text and f"{FRAMES} frames" in caplog.text
    assert capsys.readouterr().out == "" and not (tmp_path / "check.png").exists()


def test_a_missing_clip_exits_1(tmp_path, caplog):
    assert undistort.main(options(tmp_path, file=tmp_path / "no.mp4")) == 1
    assert "no.mp4" in caplog.text


def test_a_missing_model_exits_1(tmp_path, caplog):
    assert undistort.main(options(tmp_path, model=tmp_path / "no.json")) == 1
    assert "no.json" in caplog.text


def test_a_clip_of_another_size_than_the_model_exits_1(tmp_path, caplog):
    argv = options(tmp_path)
    model(2 * WIDTH, 2 * HEIGHT).save(tmp_path / "tello.json")
    assert undistort.main(argv) == 1
    assert f"{WIDTH}x{HEIGHT}" in caplog.text and f"{2 * WIDTH}x{2 * HEIGHT}" in caplog.text


@pytest.mark.parametrize(
    "given", [{"frame": "-1"}, {"frame": "x"}, {"model": None}, {"file": None}, {"out": None}]
)
def test_bad_options_exit_2(tmp_path, given):
    with pytest.raises(SystemExit) as stop:
        undistort.main(options(tmp_path, **given))
    assert stop.value.code == 2
    with pytest.raises(SystemExit) as stop:
        undistort.main(["--bogus"])
    assert stop.value.code == 2
