"""Tests for the room map's status line: what the person holding or flying
the drone is told before the map starts, while it tracks, and once it is lost."""

import numpy as np

from heimdall_drone.slam.protocol import FrameResult, SlamStats
from heimdall_drone.slam.status import LOST, LOST_AFTER_S, STARTING, TRACKING, LockStatus


def result(index: int, state: str, fps: float = 30.0) -> FrameResult:
    """A frame result at index / fps seconds, with a pose only when OK."""
    return FrameResult(index, index / fps, state, np.eye(4) if state == "OK" else None, 0)


def statuses(states: list[str], fps: float = 30.0) -> list[tuple[int, str]]:
    """Feeds the states in order and keeps (frame index, status) for each change."""
    status = LockStatus()
    changes = []
    for index, state in enumerate(states):
        text = status.update(result(index, state, fps))
        if text is not None:
            changes.append((index, text))
    return changes


def test_before_the_first_ok_it_says_how_to_start_once():
    """Not tracking yet: the start hint, given once, not every frame."""
    assert statuses(["NOT_INITIALIZED"] * 10) == [(0, STARTING)]


def test_the_first_ok_says_tracking():
    """3 frames to start, then OK: tracking from frame 3, said once."""
    assert statuses(["NOT_INITIALIZED"] * 3 + ["OK"] * 10) == [(0, STARTING), (3, TRACKING)]


def test_a_short_loss_is_not_reported():
    """Lost for half a second, then back: still tracking all along."""
    short = int(0.5 * 30)
    assert statuses(["OK"] * 5 + ["LOST"] * short + ["OK"] * 5) == [(0, TRACKING)]


def test_a_loss_longer_than_the_limit_says_lost_then_tracking_again():
    """Lost for 2 s: lost once the limit has passed, tracking again when back."""
    states = ["OK"] * 5 + ["LOST"] * 60 + ["OK"] * 5
    changes = statuses(states)
    assert [text for _, text in changes] == [TRACKING, LOST, TRACKING]
    lost_at = changes[1][0]
    assert (lost_at - 4) / 30 > LOST_AFTER_S
    assert (lost_at - 5) / 30 <= LOST_AFTER_S
    assert changes[2][0] == 65


def test_the_first_lock_time_is_kept():
    """first_ok_s is the time of the first OK frame, and stays put after."""
    status = LockStatus()
    for index, state in enumerate(["NOT_INITIALIZED"] * 6 + ["OK"] * 3 + ["LOST"] * 3 + ["OK"]):
        status.update(result(index, state))
    assert status.first_ok_s == 6 / 30


def test_the_summary_gives_the_first_lock_time_or_never():
    """The summary line ends with when the map first tracked, or that it never did."""
    stats = SlamStats()
    for index in range(5):
        stats.add_result(result(index, "NOT_INITIALIZED"))
    assert stats.summary().endswith(", never locked")
    assert stats.add_result(result(5, "OK")) is True
    assert stats.add_result(result(6, "OK")) is False
    assert stats.summary().endswith(", first locked at 0.2 s")
