"""Tests for the report's hover windows: from Mark presses when the log has
them, else from stretches flown with the sticks at zero."""

import pytest

from heimdall_drone.drift.flight_log import FlightLog, Stretch
from heimdall_drone.drift.report_windows import hover_windows, rc_nonzero_inside
from tests.flight_logs import EPOCH, entry, flight_log_lines
from tests.report_flights import hand_made_lines


def test_mark_pairs_make_the_windows():
    """Mark 1 starts a hover and mark 2 ends it; 3 and 4 make a second one."""
    log = FlightLog(hand_made_lines(marks=[12.0, 17.0, 18.0, 19.5]))
    found = hover_windows(log, min_hover_s=1.0)
    assert found.source == "marks"
    assert [(w.start_s - EPOCH, w.end_s - EPOCH) for w in found.stretches] == [
        pytest.approx((12.0, 17.0)),
        pytest.approx((18.0, 19.5)),
    ]
    assert found.mark_count == 4
    assert found.note == ""


def test_an_odd_number_of_marks_is_flagged_and_falls_back_to_zero_stick_stretches():
    """Three marks cannot all be paired, so the windows come from the sticks:
    the log's sticks-at-zero stretches: 11 s to 17 s, losing its first second
    (the one from 18 s to 20 s is under the tracker's 4 s)."""
    log = FlightLog(hand_made_lines(marks=[12.0, 17.0, 18.0]))
    found = hover_windows(log, min_hover_s=1.0)
    assert found.source == "sticks at zero"
    assert "3 marks" in found.note
    assert "odd" in found.note
    assert [round(w.start_s - EPOCH, 1) for w in found.stretches] == [12.0]


def test_a_log_with_no_marks_uses_the_zero_stick_stretches_without_a_note():
    """No marks: the hover finder from the tracker decides."""
    log = FlightLog(flight_log_lines())
    found = hover_windows(log, min_hover_s=4.0)
    assert found.source == "sticks at zero"
    assert found.note == ""
    assert found.mark_count == 0
    assert len(found.stretches) == 1


def test_windows_shorter_than_the_minimum_are_dropped():
    """A 5 s window stays at --min-hover 5, and goes at --min-hover 5.1."""
    log = FlightLog(hand_made_lines(marks=[12.0, 17.0]))
    assert len(hover_windows(log, min_hover_s=5.0).stretches) == 1
    assert hover_windows(log, min_hover_s=5.1).stretches == []


def test_a_nonzero_rc_inside_a_window_is_flagged():
    """Sticks moved at 13 s: a window over 12 s to 15 s has an rc inside, one
    over 14 s to 16 s does not (the last rc before it is the zero one)."""
    lines = hand_made_lines() + [entry(13, "rc", count=1, last="rc 0 20 0 0")]
    lines += [entry(13.5, "rc", count=1, last="rc 0 0 0 0")]
    log = FlightLog(sorted(lines, key=lambda line: line["t"]))
    assert rc_nonzero_inside(log, Stretch(EPOCH + 12, EPOCH + 15))
    assert not rc_nonzero_inside(log, Stretch(EPOCH + 14, EPOCH + 16))


def test_an_rc_in_force_at_the_start_counts_as_inside():
    """Sticks pushed before the window and still pushed when it starts."""
    lines = hand_made_lines() + [entry(11.5, "rc", count=1, last="rc 0 20 0 0")]
    log = FlightLog(sorted(lines, key=lambda line: line["t"]))
    assert rc_nonzero_inside(log, Stretch(EPOCH + 12, EPOCH + 15))


def test_the_nonzero_rc_that_ends_a_window_is_not_inside_it():
    """A zero-stick hover ends at the stick move that ends it (found on the
    11-16 flight): that rc, stamped at the window's end, is not inside it."""
    lines = hand_made_lines() + [entry(16, "rc", count=1, last="rc 0 0 0 61")]
    log = FlightLog(sorted(lines, key=lambda line: line["t"]))
    assert not rc_nonzero_inside(log, Stretch(EPOCH + 12, EPOCH + 16))
