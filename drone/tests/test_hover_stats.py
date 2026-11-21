"""Tests for the state-packet statistics of a hover: tilt, speed, acceleration."""

import pytest

from heimdall_drone.drift.flight_log import FlightLog, Stretch
from heimdall_drone.drift.hover_stats import (
    StatePackets,
    accel_stats,
    ground_bias,
    speed_stats,
    tilt_stats,
)
from tests.flight_logs import EPOCH, state
from tests.report_flights import BIAS_X, BIAS_Y, HOVER_END_S, HOVER_START_S, hand_made_lines


@pytest.fixture(scope="module")
def flight():
    """The hand-made flight's log, its state packets, and its hover's packets."""
    log = FlightLog(hand_made_lines())
    packets = StatePackets.from_lines(log.lines)
    return log, packets, packets.between(EPOCH + HOVER_START_S, EPOCH + HOVER_END_S)


def test_the_hover_holds_the_packets_inside_the_window(flight):
    """Marks at 11.95 s and 15.95 s catch the 40 packets from 12.0 s to 15.9 s."""
    assert len(flight[2]) == 40


def test_the_ground_bias_is_the_mean_before_takeoff_skipping_packets_not_ready(flight):
    """Before takeoff the first second reads agz -999 with wild agx (-500); the
    rest read the bias. The wild ones must not count."""
    log, packets, _ = flight
    bias = ground_bias(packets, log.before_takeoff())
    assert (bias.x, bias.y) == pytest.approx((BIAS_X, BIAS_Y))
    assert bias.source == "before takeoff"


def test_with_no_usable_packet_before_takeoff_the_bias_comes_from_the_first_ones_on_the_ground():
    """A stretch with no packet at all: the first 50 packets with tof 10 or
    less and agz ready, the not-ready ones skipped."""
    packets = StatePackets.from_lines(
        [state(0.0, 0, tof=5, agx=-500.0, agz=-999.0)]
        + [state(1 + i / 10, 0, tof=5, agx=-3.0, agy=2.0) for i in range(60)]
        + [state(8.0, 0, tof=100, agx=40.0, agy=40.0)]
    )
    bias = ground_bias(packets, Stretch(100.0, 101.0))
    assert (bias.x, bias.y) == pytest.approx((-3.0, 2.0))
    assert bias.source == "first packets on the ground"


def test_tilt_lists_the_distinct_degrees_and_the_share_of_packets_off_level(flight):
    """Pitch reads 0 or 1, roll 0 or -1; 14 of 40 packets are off level."""
    tilt = tilt_stats(flight[2])
    assert (tilt.pitches, tilt.rolls) == ([0, 1], [-1, 0])
    assert tilt.nonzero_share == pytest.approx(14 / 40)


def test_speed_gives_the_share_of_packets_moving_and_the_largest_reading(flight):
    """vgx reads 3 in 2 packets and vgy -5 in 2 others: 4 of 40, largest 5."""
    speed = speed_stats(flight[2])
    assert speed.nonzero_share == pytest.approx(4 / 40)
    assert speed.max_abs == 5


def test_acceleration_is_read_after_the_bias_and_integrated_twice_in_metres(flight):
    """agx is 2 milli-g above the bias throughout, 2 x 9.81e-3 m/s^2: over the
    3.9 s of the packets that moves 0.5 x a x t^2 = 0.149 m. agy alternates
    plus and minus 3 around the bias, mean 0, spread 3."""
    log, packets, hover = flight
    accel = accel_stats(hover, ground_bias(packets, log.before_takeoff()))
    assert (accel.mean_x, accel.std_x) == pytest.approx((2.0, 0.0), abs=1e-9)
    assert (accel.mean_y, accel.std_y) == pytest.approx((0.0, 3.0), abs=1e-9)
    assert accel.position_x_m == pytest.approx(0.5 * 2 * 9.81e-3 * 3.9**2, rel=1e-6)
    assert abs(accel.position_y_m) < 0.01
