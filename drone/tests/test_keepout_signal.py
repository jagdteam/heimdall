"""Tests of the keep-out signal over time (HMDL-94, decision 0007 step 7):
anything under 1 m (a person under 2 m) in any slice raises keep out, one bad
frame can neither raise nor clear it, old depth is UNKNOWN, and frames the
depth model squashed flat are skipped."""

import numpy as np

from heimdall_drone.depth.keepout import KeepOut, Settings, measure
from tests.keepout_maps import AHEAD, PERSON_AHEAD, Feed, collapsed, room, with_patch, with_slices


def test_the_signal_starts_unknown():
    """Before any depth arrives, nothing is known to be clear."""
    assert Feed().signal.state(0) is KeepOut.UNKNOWN


def test_an_open_room_becomes_clear_after_a_few_frames():
    """Clear needs 5 clear frames in a row, never just one."""
    feed = Feed()
    assert feed.send(room(3.0), times=4) is KeepOut.UNKNOWN
    assert feed.send(room(3.0), times=1) is KeepOut.CLEAR


def test_a_box_under_1_m_ahead_raises_keep_out():
    """A box at 0.8 m ahead raises keep out within two frames."""
    feed = Feed()
    feed.send(room(3.0), times=5)
    assert feed.send(with_patch(room(), *AHEAD, 0.8), times=2) is KeepOut.KEEP_OUT


def test_a_wall_under_1_m_off_to_the_side_raises_keep_out():
    """The whole frame counts, so a near wall at the side raises keep out too."""
    feed = Feed()
    assert feed.send(with_slices(room(3.0), range(5, 7), 0.6), times=2) is KeepOut.KEEP_OUT


def test_a_box_just_over_1_m_stays_clear():
    """1.2 m everywhere is outside the object distance."""
    assert Feed().send(room(1.2), times=10) is KeepOut.CLEAR


def test_a_person_at_1_5_m_raises_keep_out_but_a_box_there_does_not():
    """People get 2 m, anything else 1 m: the same 1.5 m patch flags only
    when YOLO says it is a person."""
    depth = with_patch(room(3.0), slice(12, 54), slice(34, 46), 1.5)
    as_box, as_person = Feed(), Feed()
    assert as_box.send(depth, times=10) is KeepOut.CLEAR
    assert as_person.send(depth, (PERSON_AHEAD,), times=10) is KeepOut.KEEP_OUT


def test_one_bad_frame_does_not_raise_keep_out():
    """A single frame that flags, between clear ones, is noise."""
    feed = Feed()
    feed.send(room(3.0), times=5)
    assert feed.send(with_patch(room(), *AHEAD, 0.5)) is KeepOut.CLEAR
    assert feed.send(room(3.0)) is KeepOut.CLEAR


def test_one_clear_frame_does_not_end_keep_out():
    """Once raised, keep out holds until 5 clear frames in a row."""
    feed = Feed()
    feed.send(with_patch(room(), *AHEAD, 0.5), times=3)
    assert feed.send(room(3.0), times=4) is KeepOut.KEEP_OUT
    assert feed.send(room(3.0), times=1) is KeepOut.CLEAR


def test_an_unreadable_frame_never_counts_as_clear():
    """A frame with too little readable counts against clear, as a flag does."""
    feed = Feed()
    feed.send(room(3.0), times=5)
    assert feed.send(with_slices(room(), range(0, 4), np.nan), times=2) is KeepOut.KEEP_OUT


def test_old_depth_is_unknown():
    """Depth over 0.5 s old says nothing about now (decision 0007's "clear" rule)."""
    feed = Feed()
    feed.send(room(3.0), times=5)
    assert feed.signal.state(feed.now_ms + 500) is KeepOut.CLEAR
    assert feed.signal.state(feed.now_ms + 501) is KeepOut.UNKNOWN


def test_the_signal_says_why():
    """Keep out comes with what raised it and how far, for the floor view."""
    feed = Feed()
    feed.send(with_patch(room(), *AHEAD, 0.7), times=2)
    assert feed.signal.reason() == "object at 0.70 m"


def test_a_real_wall_under_1_m_is_not_taken_for_a_collapse():
    """A flat wall at a true 0.9 m is flat but not near enough to be a
    collapse, so it still raises keep out."""
    assert not measure(room(0.9), (), Settings()).collapsed
    assert Feed().send(room(0.9), times=2) is KeepOut.KEEP_OUT


def test_collapsed_frames_neither_raise_nor_clear():
    """Collapsed frames in a clear room do not raise keep out, and collapsed
    frames while keep out is up do not count toward clearing it."""
    feed = Feed()
    feed.send(room(3.0), times=5)
    assert feed.send(collapsed(), times=3) is KeepOut.CLEAR
    blocked = Feed()
    blocked.send(with_patch(room(), *AHEAD, 0.5), times=2)
    blocked.send(collapsed(), times=3)
    assert blocked.send(room(3.0), times=4) is KeepOut.KEEP_OUT


def test_collapsed_frames_for_over_half_a_second_are_unknown():
    """Only collapsed frames for over 0.5 s means no usable depth: UNKNOWN, so
    the drone would hover, never move on an old CLEAR."""
    feed = Feed()
    feed.send(room(3.0), times=5)
    assert feed.send(collapsed(), times=5) is KeepOut.CLEAR
    assert feed.send(collapsed(), times=1) is KeepOut.UNKNOWN
