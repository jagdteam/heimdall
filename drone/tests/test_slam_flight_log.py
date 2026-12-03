"""Tests for the room map in metres from Gjallarhorn's flight log of the same
flight, run end to end with the fake runner (tests/fake_orbslam_runner.py)."""

import json
import re
from pathlib import Path

from heimdall_drone.slam.__main__ import main
from tests.samples import corner_image, write_image_mp4, write_mp4
from tests.test_slam_bridge import FAKE_CMD, SIZE


def climbing_log(path: Path, cm_per_frame: float, frames: int = 40) -> Path:
    """A flight log whose Tello climbs cm_per_frame each 1/30 s from 10 cm,
    10 state lines a second, with the video's first frame at 1 s."""
    lines = [{"ms": 1000, "type": "video-first-frame", "file": "C:\\logs\\f.mp4"}]
    for step in range(int(frames / 3) + 2):
        ms = 1000 + 100 * step
        lines.append({"ms": ms, "type": "state", "h": 10 + cm_per_frame * 3 * step})
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    return path


def test_a_flight_log_gives_the_map_in_metres(tmp_path, monkeypatch, capsys):
    """The fake camera rises 0.01 map units a frame while the Tello climbs 2 cm
    a frame: 2 m per map unit, from the 37 tracked frames."""
    monkeypatch.setenv("FAKE_RUNNER_CLIMB", "0.01")
    mp4 = write_image_mp4(tmp_path / "f.mp4", corner_image(), 40)
    log = climbing_log(tmp_path / "f.jsonl", cm_per_frame=2.0)
    code = main(
        ["--file", str(mp4), "--flight-log", str(log), "--rrd", str(tmp_path / "m.rrd")]
        + ["--runner-cmd", FAKE_CMD, *SIZE]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert re.search(
        r"scale: 2\.00 m per map unit from the Tello's height \(R² 1\.00, 37 points\)", out
    )


def test_a_flight_log_without_climb_gives_no_scale(tmp_path, monkeypatch, capsys):
    """A Tello holding its height: no scale, and the reason."""
    monkeypatch.setenv("FAKE_RUNNER_CLIMB", "0.01")
    mp4 = write_image_mp4(tmp_path / "f.mp4", corner_image(), 40)
    log = climbing_log(tmp_path / "f.jsonl", cm_per_frame=0.0)
    code = main(
        ["--file", str(mp4), "--flight-log", str(log), "--rrd", str(tmp_path / "m.rrd")]
        + ["--runner-cmd", FAKE_CMD, *SIZE]
    )
    assert code == 0
    assert "no scale: the tracked frames climb 0.00 m, under 0.5 m" in capsys.readouterr().out


def test_a_flight_log_is_only_for_a_recording(tmp_path, capsys):
    """Live, the flight log is still being written, so it is refused."""
    log = climbing_log(tmp_path / "f.jsonl", cm_per_frame=2.0)
    assert main(["--relay-port", "11116", "--flight-log", str(log)]) == 2
    assert "--file" in capsys.readouterr().err


def test_a_flight_log_with_no_video_exits_1(tmp_path, caplog):
    """A log with no first video frame has no clock to line heights up with."""
    log = tmp_path / "f.jsonl"
    log.write_text('{"ms": 100, "type": "state", "h": 50}\n')
    code = main(
        ["--file", str(write_mp4(tmp_path / "f.mp4", 5)), "--flight-log", str(log)]
        + ["--rrd", str(tmp_path / "m.rrd"), "--runner-cmd", FAKE_CMD, *SIZE]
    )
    assert code == 1
    assert "video-first-frame" in caplog.text
