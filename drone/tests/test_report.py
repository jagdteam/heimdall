"""Tests for python -m heimdall_drone.drift.report: a recorded flight's log and
MP4 in, a per-hover report (text, CSV, chart) out."""

import contextlib
import csv
import io
import re
import sys
from pathlib import Path

import pytest

from heimdall_drone.drift.report import main
from tests.flight_logs import EPOCH, entry, mark, state, write_flight_log
from tests.test_drift_cli import FRAMES, HEIGHT, PAN_PX, WIDTH, write_panning_mp4

# The hover the made-up flight's marks cut: 1.0 s to 5.0 s, 120 frames panning 2 px left each.
HOVER_FRAMES = 120


def write_marked_log(path: Path, marks: tuple[float, ...] = (1.0, 5.0)) -> Path:
    """A log for the panning MP4: video from 0 s, takeoff at 0.2 s, flying from
    0.3 s, sticks at zero from 0.4 s, level and still throughout, with a Mark
    press at each of marks (offsets in seconds, numbered from 1)."""
    lines = [entry(0.0, "video-first-frame", epochMs=EPOCH * 1000, width=WIDTH, height=HEIGHT)]
    lines += [entry(-0.5, "video-start", relayPort=11112)]
    lines += [state(tenth / 10, 0) for tenth in range(61)]
    lines += [entry(0.2, "phase", phase="takingoff", basePhase="takingoff")]
    lines += [entry(0.3, "phase", phase="flying", basePhase="flying")]
    # 30 rc frames a second: the change at 0.4 s, then the unchanged frames each second.
    lines += [entry(0.4, "rc", count=1, last="rc 0 0 0 0")]
    lines += [entry(1.4, "rc", count=29, last="rc 0 0 0 0")]
    lines += [entry(2.4, "rc", count=30, last="rc 0 0 0 0")]
    lines += [mark(offset, number) for number, offset in enumerate(marks, start=1)]
    lines += [entry(5.9, "phase", phase="landing", basePhase="landing")]
    return write_flight_log(path, sorted(lines, key=lambda line: line["t"]))


@pytest.fixture(scope="module")
def flight(tmp_path_factory) -> tuple[Path, Path]:
    """One made-up flight's log and MP4, shared by the tests below."""
    folder = tmp_path_factory.mktemp("flight")
    return write_marked_log(folder / "f.jsonl"), write_panning_mp4(folder / "f.mp4")


@pytest.fixture(scope="module")
def run(flight, tmp_path_factory):
    """The report run once with a wall distance and a live CSV: its exit code,
    output folder, and printed text."""
    out = tmp_path_factory.mktemp("out")
    live = out.parent / "live.csv"
    rows = ["seq,ts,sent,dx,dy,ok"]
    # One row each 0.1 s over the hover, 41 of them, each reading 6 px left.
    rows += [f"{i},{round((EPOCH + 1 + i / 10) * 1000)},1,-6.0,0.0,true" for i in range(41)]
    live.write_text("\n".join(rows) + "\n", encoding="utf-8")
    args = [str(flight[0]), str(flight[1]), "--out", str(out), "--min-hover", "3"]
    args += ["--wall-cm", "200", "--live", str(live)]
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        code = main(args)
    return code, out, printed.getvalue()


def test_the_report_exits_0_and_writes_its_files(run):
    """report.md, hover-1.csv and hover-1.png are in the output folder."""
    code, out, _ = run
    assert code == 0
    assert sorted(p.name for p in out.iterdir()) == ["hover-1.csv", "hover-1.png", "report.md"]
    assert (out / "hover-1.png").stat().st_size > 1000


def test_the_report_file_holds_the_printed_text(run):
    """report.md is the same text the command printed."""
    _, out, printed = run
    assert (out / "report.md").read_text(encoding="utf-8").strip() == printed.strip()


def test_the_data_checks_come_first(run):
    """State packets a second, gaps, frames, first frame against video-start,
    marks, and rc frames a second."""
    text = (run[1] / "report.md").read_text(encoding="utf-8")
    top = text.split("hover 1")[0]
    assert "state packets: 10.0 a second" in top
    assert "gaps over 250 ms: 0" in top
    assert f"video frames: {FRAMES}" in top
    assert "first frame 0.5" in top
    assert "marks found: 2" in top
    assert "rc frames a second: 30.0" in top


def test_the_hover_block_gives_each_signal_with_its_note(run):
    """Each block line is there, with the note beside tilt, speed and acceleration."""
    text = (run[1] / "report.md").read_text(encoding="utf-8")
    assert "hover 1" in text
    assert re.search(
        r"tilt: pitch \[0\], roll \[0\], 0% of packets nonzero \(whole degrees only\)", text
    )
    assert re.search(r"speed: .*0%.*\(almost always 0 on this drone\)", text)
    assert "(bias and noise, not position)" in text
    assert re.search(r"height: tof mean 120\.0 cm", text)


def test_the_camera_line_reads_the_pan_and_a_scale_of_1(run):
    """120 frames at 2 px left: slide dx about -240 px, dy about 0, scale about 1."""
    text = (run[1] / "report.md").read_text(encoding="utf-8")
    camera = next(line for line in text.splitlines() if "camera: raw slide" in line)
    dx = float(re.search(r"dx ([-+.\d]+)", camera).group(1))
    assert dx == pytest.approx(-PAN_PX * HOVER_FRAMES, rel=0.05)
    scale = float(re.search(r"scale x([.\d]+)", camera).group(1))
    assert scale == pytest.approx(1.0, abs=0.02)


def test_a_wall_distance_adds_centimeters(run):
    """With --wall-cm 200: 240 px at 200 cm is about 57 cm sideways, and no forward move."""
    text = (run[1] / "report.md").read_text(encoding="utf-8")
    cm = next(line for line in text.splitlines() if "wall 200 cm" in line)
    sideways = float(re.search(r"sideways ([-+.\d]+) cm", cm).group(1))
    assert abs(sideways) == pytest.approx(57, rel=0.1)
    assert "forward/back" in cm


def test_a_live_csv_adds_the_live_sums_and_the_difference(run):
    """41 live rows of -6 px sum to -246 px against the camera's -240: about -2.5%."""
    text = (run[1] / "report.md").read_text(encoding="utf-8")
    live = next(line for line in text.splitlines() if "live tracker:" in line)
    assert "41 rows" in live
    assert "dx -246.0" in live
    assert re.search(r"\([-+][0-3]\.\d% vs the camera slide\)", live)


def test_the_hover_csv_has_one_row_per_state_packet_with_the_camera_columns(run):
    """The window 1.0 s to 5.0 s holds 41 packets (the end is included)."""
    with (run[1] / "hover-1.csv").open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    assert list(rows[0]) == [
        "time_s", "pitch", "roll", "vgx", "vgy", "agx", "agy", "tof", "yaw",
        "camera_dx_px", "camera_dy_px", "camera_scale",
    ]  # fmt: skip
    assert len(rows) == 41
    assert float(rows[0]["time_s"]) == pytest.approx(0.0, abs=0.01)
    assert float(rows[-1]["camera_dx_px"]) == pytest.approx(-PAN_PX * HOVER_FRAMES, rel=0.05)


def test_without_matplotlib_everything_but_the_chart_is_written(
    flight, tmp_path, monkeypatch, capsys
):
    """With matplotlib missing the PNG is skipped, one line says how to install
    it, and the exit code is still 0."""
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    monkeypatch.setitem(sys.modules, "matplotlib.pyplot", None)
    out = tmp_path / "out"
    code = main([str(flight[0]), str(flight[1]), "--out", str(out), "--min-hover", "3"])
    assert code == 0
    assert sorted(p.name for p in out.iterdir()) == ["hover-1.csv", "report.md"]
    assert 'pip install -e ".[report]"' in capsys.readouterr().out


def test_hovers_shorter_than_the_minimum_are_left_out_and_the_report_says_so(flight, tmp_path):
    """The default minimum is 10 s: the 4 s hover is dropped."""
    out = tmp_path / "out"
    assert main([str(flight[0]), str(flight[1]), "--out", str(out)]) == 0
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "no hovers of 10 s or more" in text
    assert not list(out.glob("hover-*"))


def test_a_missing_video_exits_1(flight, tmp_path):
    """A recording that is not there exits 1."""
    assert main([str(flight[0]), str(tmp_path / "gone.mp4"), "--out", str(tmp_path)]) == 1


def test_the_camera_line_sets_the_anchored_scale_beside_the_start_to_end_one(run):
    """The scale reads 'scale x<anchored> (start to end frame x<direct>)', or n/a
    for the direct one when the hover slid too far to match its two frames."""
    text = (run[1] / "report.md").read_text(encoding="utf-8")
    camera = next(line for line in text.splitlines() if "camera: raw slide" in line)
    assert re.search(r"scale x[.\d]+ \(start to end frame (x[.\d]+|n/a)\)", camera)
