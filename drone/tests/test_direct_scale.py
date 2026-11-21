"""Tests for direct_scales: the picture's scale between a hover's first and
last frame, read straight from the video."""

import pytest

from heimdall_drone.drift.direct_scale import direct_scales, disagreement_note
from heimdall_drone.drift.flight_log import FlightLog, Stretch
from heimdall_drone.drift.shift_series import ShiftSeries
from tests.test_drift_cli import write_panning_mp4
from tests.test_report import write_marked_log


@pytest.fixture(scope="module")
def flight(tmp_path_factory):
    """The made-up panning flight, with its picture series."""
    folder = tmp_path_factory.mktemp("direct")
    log_path, video = write_marked_log(folder / "f.jsonl"), write_panning_mp4(folder / "f.mp4")
    log = FlightLog.from_path(log_path)
    return log, video, ShiftSeries.from_recording(log, video)


def test_a_pure_pan_reads_a_direct_scale_near_1_for_each_hover(flight):
    """Two short stretches of the panning video, one scale each, both x1.0."""
    log, video, series = flight
    first_s = log.first_frame_s
    windows = [Stretch(first_s + 1.0, first_s + 1.5), Stretch(first_s + 3.0, first_s + 3.5)]
    scales = direct_scales(series, video, windows)
    assert scales == pytest.approx([1.0, 1.0], abs=0.01)


def test_a_note_appears_only_when_the_two_scales_differ_by_more_than_5_percent():
    """x1.757 against x0.86 disagrees; x1.04 against x1.0 does not; NaN gives no note."""
    assert disagreement_note(1.757, 0.86) == " (disagree, check the side video)"
    assert disagreement_note(1.04, 1.0) == ""
    assert disagreement_note(1.04, float("nan")) == ""
