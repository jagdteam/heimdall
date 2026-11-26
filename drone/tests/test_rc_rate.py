"""Tests for the report's rc rate: Gjallarhorn logs an rc event with count 1
when the stick text changes and, once a second, one whose count is the number
of unchanged frames since the last event."""

import pytest

from heimdall_drone.drift.report_text import rc_frames_per_second
from tests.flight_logs import entry


def rc_events(fps: int, seconds: int, changes_at: set[float]) -> list[dict]:
    """The rc events Gjallarhorn would log for frames sent fps a second for
    seconds seconds (the first at 0 s): a count-1 event at each change, and
    each whole second the unchanged frames sent since the last event."""
    lines, counted, text = [], 0, 0
    for frame in range(fps * seconds + 1):
        when = frame / fps
        if when == 0 or when in changes_at:
            text += 1
            counted = 0
            lines.append(entry(when, "rc", count=1, last=f"rc {text} 0 0 0"))
        else:
            counted += 1
        if frame % fps == fps - 1 and counted:
            lines.append(entry((frame + 1) / fps - 1 / fps, "rc", count=counted, last="rc"))
            counted = 0
    return lines


@pytest.mark.parametrize("fps", [20, 14])
def test_the_rate_is_every_counted_frame_over_the_time_between_the_first_and_last_event(fps):
    """Frames sent at fps a second with changes mixed in: the rate is fps."""
    lines = rc_events(fps, 10, {2.0, 2.5, 7.0})
    assert rc_frames_per_second(lines) == pytest.approx(fps, rel=0.1)


def test_a_hand_counted_log_gives_its_exact_rate():
    """Counts 1 + 19 + 20 + 1 + 19 = 60 over 3 s is 20 a second."""
    lines = [
        entry(0.0, "rc", count=1, last="rc 0 0 0 0"),
        entry(1.0, "rc", count=19, last="rc 0 0 0 0"),
        entry(2.0, "rc", count=20, last="rc 0 0 0 0"),
        entry(2.5, "rc", count=1, last="rc 0 20 0 0"),
        entry(3.0, "rc", count=19, last="rc 0 20 0 0"),
    ]
    assert rc_frames_per_second(lines) == pytest.approx(20.0)


def test_one_event_or_none_gives_no_rate():
    """A rate needs a time between two events."""
    assert rc_frames_per_second([]) is None
    assert rc_frames_per_second([entry(1.0, "rc", count=1, last="rc 0 0 0 0")]) is None
