"""Tests for the report's Hold mode: windows split by hold events, the nudge
summary, the 10 s drift of each window, and the Hold comparison."""

import contextlib
import csv
import io
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np
import pytest

from heimdall_drone.drift.flight_log import FlightLog
from heimdall_drone.drift.report import main
from heimdall_drone.drift.report_windows import hover_windows, nudges_inside
from tests.flight_logs import EPOCH, entry, mark, state, write_flight_log
from tests.report_flights import hand_made_lines
from tests.test_drift_cli import FPS, HEIGHT, WIDTH


def hold(offset_s: float, on: bool, why: str) -> dict:
    """A hold switch line at offset_s seconds."""
    return entry(offset_s, "hold", on=on, why=why)


def rc(offset_s: float, text: str, count: int = 1) -> dict:
    """An rc line carrying count frames of the stick text."""
    return entry(offset_s, "rc", count=count, last=text)


def with_lines(lines: list[dict]) -> FlightLog:
    """hand_made_lines() (one hover marked 12 s to 17 s) plus lines, in time order."""
    return FlightLog(sorted(hand_made_lines(marks=[12.0, 17.0]) + lines, key=lambda x: x["t"]))


def spans(found) -> list[tuple[float, float, bool]]:
    """(start, end, hold) of each window, seconds after EPOCH."""
    return [
        (round(w.start_s - EPOCH, 2), round(w.end_s - EPOCH, 2), w.hold) for w in found.stretches
    ]


def test_no_hold_events_gives_the_old_windows_all_hold_off():
    """Without hold events every window is Hold off and nothing is labelled."""
    found = hover_windows(FlightLog(hand_made_lines(marks=[12.0, 17.0])), 1.0)
    assert spans(found) == [(12.0, 17.0, False)]
    assert not found.hold_seen
    assert found.note == ""


def test_a_mark_pair_and_a_hold_pair_make_two_labelled_windows():
    """Hold off from the marks, Hold on from its on and off events, with the why."""
    log = with_lines([hold(18, True, "button"), hold(19.5, False, "stick")])
    found = hover_windows(log, 1.0)
    assert spans(found) == [(12.0, 17.0, False), (18.0, 19.5, True)]
    assert [w.why for w in found.stretches] == ["", "stick"]
    assert found.hold_seen


def test_a_mark_window_overlapping_a_hold_window_is_dropped():
    """The mark pair 12 to 17 s is inside Hold on, so only the Hold-on window stays."""
    log = with_lines([hold(11, True, "key"), hold(18, False, "land")])
    assert spans(hover_windows(log, 1.0)) == [(11.0, 18.0, True)]


def test_a_hold_on_with_no_off_ends_at_the_last_line_with_a_note():
    """The window runs to the log's last line (22 s) and the note says why."""
    log = with_lines([hold(18, True, "pad")])
    found = hover_windows(log, 1.0)
    assert found.stretches[-1].hold
    assert found.stretches[-1].end_s - EPOCH == pytest.approx(22.0)
    assert "no Hold off" in found.note
    assert found.stretches[-1].why == ""


def test_nudges_up_to_20_are_not_pilot_input_and_are_summarised():
    """lr and fb up to 20 are expected; the summary has the maxes, the share of
    nonzero rc frames and the lr sign flips (the base flight has a zero rc at 18 s)."""
    log = with_lines(
        [
            hold(18, True, "button"),
            rc(18.5, "rc 15 -20 0 0"),
            rc(18.7, "rc -10 0 0 0"),
            rc(18.9, "rc 12 0 0 0"),
            rc(19.0, "rc 0 0 0 0", count=6),
            hold(19.5, False, "camera"),
        ]
    )
    window = hover_windows(log, 1.0).stretches[-1]
    nudges = nudges_inside(log, window)
    assert (nudges.max_lr, nudges.max_fb) == (15, 20)
    assert nudges.nonzero_share == pytest.approx(3 / 10)
    assert nudges.lr_flips == 2
    assert nudges.why == "camera"
    assert not nudges.pilot_input


def test_an_rc_of_50_inside_hold_on_is_pilot_input():
    """A value over 20 is not Hold's."""
    log = with_lines(
        [hold(18, True, "button"), rc(18.5, "rc 0 50 0 0"), hold(19.5, False, "stick")]
    )
    window = hover_windows(log, 1.0).stretches[-1]
    assert nudges_inside(log, window).pilot_input


# The flight for the report runs: a 6 s video that slides 2 px a frame in its
# first half and pan_after px a frame in its second.
HOLD_OFF_START, HOLD_ON_START, WINDOW_S = 0.5, 3.0, 2.0


def write_two_speed_mp4(path: Path, pan_after: int) -> Path:
    """180 frames: 2 px a frame for the first 90, pan_after px a frame after."""
    pans = [2 if index < 90 else pan_after for index in range(180)]
    positions = np.concatenate([[0], np.cumsum(pans)])
    noise = np.random.default_rng(4).integers(0, 256, (HEIGHT, WIDTH + int(positions[-1]), 3))
    scene = cv2.GaussianBlur(noise.astype(np.uint8), (5, 5), 1.5)
    with av.open(str(path), "w", format="mp4") as container:
        stream = container.add_stream("libx264", rate=FPS, options={"crf": "18", "bf": "0"})
        stream.width, stream.height, stream.pix_fmt = WIDTH, HEIGHT, "yuv420p"
        for index in range(180):
            left = int(positions[index])
            view = np.ascontiguousarray(scene[:, left : left + WIDTH])
            video = av.VideoFrame.from_ndarray(view, format="bgr24")
            video.pts, video.time_base = index, Fraction(1, FPS)
            container.mux(stream.encode(video))
        container.mux(stream.encode(None))
    return path


def write_hold_log(path: Path, extra: list[dict], hold_off: bool = True) -> Path:
    """Video from 0 s, flying from 0.3 s, a Hold-off hover marked at 0.5 s to
    2.5 s, Hold on from 3.0 s (off at 5.0 s unless hold_off is False) with
    nudges, level and still throughout."""
    lines = [entry(0.0, "video-first-frame", epochMs=EPOCH * 1000, width=WIDTH, height=HEIGHT)]
    lines += [entry(-0.5, "video-start", relayPort=11112)]
    lines += [state(tenth / 10, 0) for tenth in range(61)]
    lines += [entry(0.2, "phase", phase="takingoff", basePhase="takingoff")]
    lines += [entry(0.3, "phase", phase="flying", basePhase="flying")]
    lines += [rc(0.4, "rc 0 0 0 0"), rc(1.4, "rc 0 0 0 0", count=29)]
    lines += [mark(HOLD_OFF_START, 1), mark(HOLD_OFF_START + WINDOW_S, 2)]
    lines += [hold(HOLD_ON_START, True, "button"), rc(3.5, "rc 10 0 0 0")]
    lines += [rc(3.7, "rc -10 0 0 0"), rc(3.9, "rc 8 0 0 0")]
    if hold_off:
        lines += [hold(HOLD_ON_START + WINDOW_S, False, "stick")]
    lines += [entry(5.9, "phase", phase="landing", basePhase="landing")]
    return write_flight_log(path, sorted(lines + extra, key=lambda line: line["t"]))


def run_report(
    tmp_path: Path, pan_after: int, extra: list[dict] | None = None, hold_off: bool = True
) -> tuple[str, Path]:
    """Runs the report on the two-speed flight; returns the text and the out folder."""
    log = write_hold_log(tmp_path / "f.jsonl", extra or [], hold_off)
    video = write_two_speed_mp4(tmp_path / "f.mp4", pan_after)
    out = tmp_path / "out"
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        code = main([str(log), str(video), "--out", str(out), "--min-hover", "1.5"])
    assert code == 0
    return printed.getvalue(), out


def csv_holds(path: Path) -> set[str]:
    """The values of a hover CSV's hold column."""
    with path.open(newline="", encoding="utf-8") as file:
        return {row["hold"] for row in csv.DictReader(file)}


def test_the_report_labels_windows_and_passes_when_hold_on_drifts_a_quarter_or_less(tmp_path):
    """Hold on slides 0 px a frame against 2 for Hold off: ratio 0, PASS."""
    text, out = run_report(tmp_path, pan_after=0)
    assert "hover 1 (Hold off):" in text
    assert "hover 2 (Hold on):" in text
    assert "shorter than 10 s" in text
    assert "nudges: max |lr| 10, max |fb| 0" in text
    assert "Hold off because: stick" in text
    assert "FLAG" not in text
    assert "Hold comparison" in text
    assert "(PASS;" in text
    assert "rocking hint" in text
    assert csv_holds(out / "hover-1.csv") == {"0"}
    assert csv_holds(out / "hover-2.csv") == {"1"}


def test_the_comparison_says_not_yet_when_hold_on_drifts_as_much_as_hold_off(tmp_path):
    """Same 2 px a frame in both: ratio near 1, not yet."""
    text, _ = run_report(tmp_path, pan_after=2)
    assert "(not yet;" in text
    assert "(PASS" not in text


def test_a_pilot_rc_inside_hold_on_is_flagged_in_the_report(tmp_path):
    """An rc of 50 inside the Hold-on window gets the pilot-input flag."""
    text, _ = run_report(tmp_path, pan_after=0, extra=[rc(4.0, "rc 0 50 0 0")])
    assert "FLAG: pilot input inside this Hold-on window" in text


def test_an_unmatched_hold_on_is_reported_with_a_note(tmp_path):
    """Hold on with no off: the report runs and says so."""
    text, _ = run_report(tmp_path, pan_after=0, hold_off=False)
    assert "no Hold off" in text
    assert "Hold off because: none" in text
