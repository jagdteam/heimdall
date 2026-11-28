"""Tests for the calibration's command line: it writes a model only when the
model passes every check, and exits 1 or 2 with why otherwise. The clips are
the rendered boards from test_calibration, written as MP4."""

import re
from pathlib import Path

import av
import pytest

from heimdall_drone import calibration, calibration_checks
from heimdall_drone.camera_model import CameraModel
from tests.test_calibration import HEIGHT, PATTERN, WIDTH, true_model, views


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
        rf"focal length \d+ px \(moves up to [\d.]+% on half the views\), "
        rf"board tilted 30 degrees or more in \d+ views \(most \d+\), "
        rf"wrote {re.escape(str(out))}",
        line,
    )
    assert match and int(match[1]) >= 10 and float(match[2]) < 0.5
    assert CameraModel.load(out).pattern == PATTERN


def test_a_model_that_fails_a_check_is_not_written(tmp_path, monkeypatch, capsys, caplog):
    failing = calibration_checks.Calibration(
        true_model(rms_px=0.8), calibration_checks.Checks(0.3, 0, 12.0)
    )
    monkeypatch.setattr(calibration, "calibrate_checked", lambda *args, **kwargs: failing)
    clip = write_clip(tmp_path / "board.mp4", views()[:1])
    out = tmp_path / "tello.json"
    assert calibration.main(options(file=clip, out=out)) == 1
    assert "rms reprojection error 0.80 px" in capsys.readouterr().out
    assert "not under 0.5 px" in caplog.text and "moves 30%" in caplog.text
    assert "in only 0 views (the most is 12)" in caplog.text
    assert "wrote nothing" in caplog.text and not out.exists()


def test_the_command_line_refuses_a_clip_of_a_board_kept_face_on(tmp_path, capsys, caplog):
    clip = write_clip(tmp_path / "board.mp4", views(tilt=0.02, count=20))
    out = tmp_path / "tello.json"
    assert calibration.main(options(file=clip, out=out)) == 1
    assert "calibrated from" in capsys.readouterr().out
    assert "refitted on half the views" in caplog.text and "in only 0 views" in caplog.text
    assert "wrote nothing" in caplog.text and not out.exists()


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
