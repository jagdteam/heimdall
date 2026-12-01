"""Tests of one frame's keep-out reading (HMDL-94, decision 0007 step 7): the
whole frame is split into 7 vertical slices like a radar sweep, each judged on
its own; the most central open slice is the suggested turn; the Tello's
downward sensor says when the drone is too close to the floor; and a frame the
depth model squashed flat is recognised."""

import numpy as np
import pytest

from heimdall_drone.depth.keepout import (
    Settings,
    climb_needed_m,
    measure,
    slice_columns,
    suggest_turn,
)
from tests.keepout_maps import (
    COLS,
    PERSON_AHEAD,
    PERSON_LEFT,
    collapsed,
    room,
    with_patch,
    with_slices,
)


def test_the_frame_is_split_into_seven_slices_covering_every_column():
    """The 7 slices meet edge to edge and cover all 80 columns."""
    edges = [slice_columns(COLS, k, 7) for k in range(7)]
    assert edges[0][0] == 0 and edges[-1][1] == COLS
    assert all(a[1] == b[0] for a, b in zip(edges, edges[1:], strict=False))


def test_an_open_room_measures_its_distance_in_every_slice():
    """With nothing near, every slice sees the room itself."""
    reading = measure(room(3.0), (), Settings())
    assert reading.object_m == pytest.approx(3.0)
    assert reading.slices_m == pytest.approx((3.0,) * 7)
    assert reading.person_m is None


def test_a_wall_at_the_left_edge_counts():
    """The whole frame counts: a wall at 0.5 m filling the two left slices is
    the nearest thing, though it is not straight ahead."""
    reading = measure(with_slices(room(3.0), range(0, 2), 0.5), (), Settings())
    assert reading.object_m == pytest.approx(0.5)
    assert reading.slices_m[0] == pytest.approx(0.5)
    assert reading.slices_m[3] == pytest.approx(3.0)


def test_one_bad_pixel_is_not_an_obstacle():
    """A single pixel at 0.2 m is noise: each slice's low percentile ignores it."""
    reading = measure(with_patch(room(3.0), slice(30, 31), slice(40, 41), 0.2), (), Settings())
    assert reading.object_m == pytest.approx(3.0)


def test_an_obstacle_in_a_tenth_of_one_slice_counts():
    """A box filling 10% of one slice is seen: over the 5% the percentile skips.
    Judging slice by slice keeps a small box from being lost in the whole frame."""
    # Slice 3 is 60 x 12 = 720 pixels; 9 x 8 = 72 is 10% of it.
    reading = measure(with_patch(room(3.0), slice(25, 34), slice(36, 44), 0.6), (), Settings())
    assert reading.object_m == pytest.approx(0.6)


def test_a_person_anywhere_in_view_is_measured_on_their_own_pixels():
    """A person box holds the person and the room behind them; the low
    percentile inside it is the person, wherever they stand in the frame."""
    depth = with_patch(room(3.0), slice(12, 54), slice(1, 9), 1.0)
    assert measure(depth, (PERSON_LEFT,), Settings()).person_m == pytest.approx(1.0)


def test_the_scale_corrects_the_models_distances():
    """The Tello's lens makes every distance off by one factor; the scale fixes it."""
    assert measure(room(2.0), (), Settings(scale=1.25)).object_m == pytest.approx(2.5)


def test_a_mostly_unreadable_slice_reads_nothing():
    """A slice under half readable gives no distance, never one from the few pixels left."""
    depth = with_patch(room(), slice(0, 40), slice(34, 46), np.nan)  # 40 of 60 rows of slice 3
    assert measure(depth, (), Settings()).slices_m[3] is None


def test_a_frame_with_most_slices_unreadable_reads_nothing():
    """With under half the slices readable, the frame is unreadable: never clear."""
    reading = measure(with_slices(room(), range(0, 4), np.nan), (), Settings())
    assert reading.object_m is None and not reading.readable


def test_straight_ahead_open_suggests_no_turn():
    """With straight ahead clear, the suggestion is to keep the heading."""
    turn = suggest_turn(measure(room(3.0), (), Settings()), Settings())
    assert turn is not None and turn.degrees == 0 and turn.open_m == pytest.approx(3.0)


def test_a_wall_on_the_left_suggests_the_smallest_turn_right():
    """With the left four slices blocked, the suggestion is the nearest open
    slice to the right: slice 4, whose centre is about 8.5 degrees right."""
    depth = with_slices(room(3.0), range(0, 4), 0.6)
    turn = suggest_turn(measure(depth, (), Settings()), Settings())
    assert turn is not None and turn.degrees == pytest.approx(8.5, abs=0.5)
    assert turn.open_m == pytest.approx(3.0)


def test_a_wall_on_the_right_suggests_turning_left():
    """Blocked on the right and ahead, the suggestion is a turn left (negative)."""
    depth = with_slices(room(3.0), range(3, 7), 0.6)
    turn = suggest_turn(measure(depth, (), Settings()), Settings())
    assert turn is not None and turn.degrees == pytest.approx(-8.5, abs=0.5)


def test_a_person_blocks_their_slice_at_2_m():
    """A person at 1.5 m ahead blocks straight ahead, though a box there would not."""
    depth = with_patch(room(3.0), slice(12, 54), slice(34, 46), 1.5)
    turn = suggest_turn(measure(depth, (PERSON_AHEAD,), Settings()), Settings())
    assert turn is not None and turn.degrees != 0


def test_nothing_open_in_view_suggests_nothing():
    """Blocked across the whole view: no direction to suggest; the camera
    cannot see behind or to the sides, so it never guesses."""
    assert suggest_turn(measure(room(0.6), (), Settings()), Settings()) is None


def test_under_half_a_metre_above_the_floor_needs_a_climb():
    """At 0.3 m by the downward sensor, the drone needs to climb 0.2 m."""
    assert climb_needed_m(30, Settings()) == pytest.approx(0.2)


def test_at_or_over_half_a_metre_needs_no_climb():
    """At 0.5 m or higher, no climb is needed."""
    assert climb_needed_m(50, Settings()) is None
    assert climb_needed_m(85, Settings()) is None


def test_no_sensor_reading_says_nothing_about_the_floor():
    """With no height reading, the floor rule says nothing rather than guess."""
    assert climb_needed_m(None, Settings()) is None


def test_a_collapsed_frame_is_recognised():
    """A frame that is flat and near all over says nothing about the room."""
    assert measure(collapsed(), (), Settings()).collapsed
    assert not measure(room(3.0), (), Settings()).collapsed
