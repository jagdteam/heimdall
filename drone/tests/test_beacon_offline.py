"""Tests for the offline beacon finder: a recorded flight in, a per-second
summary out, plus a per-frame CSV and a debug video when asked."""

from fractions import Fraction
from pathlib import Path

import av
import pytest

from heimdall_drone.beacon.offline import main
from heimdall_drone.recording import read_recording
from tests.beacon_scenes import Dot, centre_offset
from tests.test_beacon_live import tello_frames


def write_flight(path: Path, seconds: float, dots: list[Dot]) -> Path:
    """Writes a Tello-size scene as an MP4 at 30 fps, the way Gjallarhorn records."""
    with av.open(str(path), "w", format="mp4") as container:
        stream = container.add_stream("libx264", rate=30, options={"preset": "ultrafast"})
        stream.width, stream.height, stream.pix_fmt = 960, 720, "yuv420p"
        for index, frame in enumerate(tello_frames(seconds, dots)):
            video = frame.video.reformat(format="yuv420p")
            video.pts, video.time_base = index, Fraction(1, 30)
            container.mux(stream.encode(video))
        container.mux(stream.encode(None))
    return path


@pytest.fixture(scope="module")
def flight(tmp_path_factory) -> Path:
    """Two seconds of the two LEDs blinking side by side, 120 px apart at full size."""
    path = tmp_path_factory.mktemp("flight") / "flight.mp4"
    return write_flight(path, 2.0, [Dot(100, 110), Dot(130, 110)])


def test_each_second_says_how_often_and_where_the_beacon_was_found(flight, capsys):
    """Second 0 is mostly warming up; in second 1 every frame finds it, with
    the medians of dx, dy and ds in full-frame pixels."""
    assert main(["--file", str(flight)]) == 0
    lines = capsys.readouterr().out.splitlines()
    second_1 = next(line for line in lines if line.split()[0] == "1")
    found, dx, dy, ds = second_1.split()[1:5]
    assert found == "30/30"
    expected_dx, expected_dy = centre_offset(115, 110)
    assert float(dx) == pytest.approx(4 * expected_dx, abs=2.0)
    assert float(dy) == pytest.approx(4 * expected_dy, abs=2.0)
    assert float(ds) == pytest.approx(120.0, abs=3.0)
    assert any(line.startswith("found in") for line in lines)


def test_the_csv_has_a_row_per_frame(flight, tmp_path):
    """One header and one row per frame, with ok, dx, dy, ds."""
    csv = tmp_path / "beacon.csv"
    assert main(["--file", str(flight), "--csv", str(csv)]) == 0
    lines = csv.read_text().splitlines()
    assert lines[0] == "time_s,ok,dx,dy,ds,blobs"
    assert len(lines) == 61
    assert lines[-1].split(",")[1] == "true"


def test_the_debug_video_has_every_frame_at_the_searched_size(flight, tmp_path):
    """The debug MP4 holds each frame, shrunk as searched, with the blobs drawn."""
    debug = tmp_path / "debug.mp4"
    assert main(["--file", str(flight), "--debug-mp4", str(debug)]) == 0
    frames = list(read_recording(debug))
    assert len(frames) == 60
    assert (frames[0].width, frames[0].height) == (480, 360)


def test_a_missing_file_exits_2_naming_it(tmp_path, caplog):
    """A recording that cannot be read is logged as an error, not a crash."""
    missing = tmp_path / "nothing.mp4"
    assert main(["--file", str(missing)]) == 2
    assert "nothing.mp4" in caplog.text
