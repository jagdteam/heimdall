"""Tests of the drone altitude (docs/data-schema.md, Drone altitude): takeoff
and landing from the motor timer, the node correction while the node is ok,
the fallback to the drone's own height, and the ceiling margin and alert."""

import pytest

from heimdall_server.altitude import (
    AltitudeTracker,
    DroneState,
    NodeReference,
    pressure_height_m,
)

CEILING_M = 3.0
ALERT_MARGIN_M = 0.5
P0 = 1009.842
OK = NodeReference(p_hpa=P0, ok=True)


def state(
    t_ms: int, motor_s: int, baro_m: float = 40.0, h_cm: int = 0, tof_cm: int = 10
) -> DroneState:
    """A drone state at t_ms with the given motor time, barometer, height, and
    floor distance, on the floor (10 cm) unless tof_cm says otherwise."""
    return DroneState(
        drone="tello-01",
        ts=t_ms,
        baro_m=baro_m,
        h_cm=h_cm,
        tof_cm=tof_cm,
        bat_pct=80,
        motor_s=motor_s,
    )


@pytest.fixture
def tracker() -> AltitudeTracker:
    """A tracker for a 3 m ceiling with the 0.5 m alert margin."""
    return AltitudeTracker(ceiling_m=CEILING_M, alert_margin_m=ALERT_MARGIN_M)


def take_off(tracker: AltitudeTracker, baro_m: float = 40.0, node=OK, at_ms: int = 3000):
    """Feeds 3 s of motors off from 0, then the first counting state at at_ms,
    and returns the altitude for that first state."""
    for t in range(0, at_ms, 100):
        assert tracker.update(state(t, 0, baro_m), node) is None
    return tracker.update(state(at_ms, 1, baro_m), node)


def test_pressure_height_is_zero_at_standard_sea_level():
    """H(p) is the standard atmosphere's height for pressure p: 0 m at 1013.25 hPa."""
    assert pressure_height_m(1013.25) == 0.0
    assert pressure_height_m(P0) == pytest.approx(28.41, abs=0.01)


def test_one_hpa_is_about_8_3_m_near_sea_level():
    """The schema's rule of thumb: near sea level 1 hPa is about 8.3 m."""
    assert pressure_height_m(P0) - pressure_height_m(P0 + 1) == pytest.approx(8.34, abs=0.01)


def test_there_is_no_altitude_before_takeoff(tracker):
    """While the motor timer stays frozen the drone is on the ground: no altitude."""
    for t in range(0, 10_000, 100):
        assert tracker.update(state(t, 0), OK) is None


def test_takeoff_is_the_motor_timer_counting_after_being_frozen(tracker):
    """The first state whose motor time moves after 2.5 s or more frozen is
    the takeoff, and its height above the takeoff point is 0."""
    first = take_off(tracker)
    assert first is not None
    assert first.alt_m == pytest.approx(0.0)
    assert first.corrected is True


def test_a_timer_frozen_for_under_2_5_s_is_not_a_takeoff(tracker):
    """A feed that starts off the floor with the timer counting within 2.5 s
    gives no takeoff, so a drone already flying is never given a wrong takeoff point."""
    assert tracker.update(state(0, 0, tof_cm=81), OK) is None
    assert tracker.update(state(2400, 1, tof_cm=81), OK) is None
    assert tracker.update(state(3400, 2, tof_cm=81), OK) is None


def test_a_drone_on_the_floor_at_the_first_state_can_take_off_at_once(tracker):
    """A feed that starts with the drone on the floor (tof_cm 10) counts its
    motors as off already, so a takeoff 1 s later is not missed."""
    assert tracker.update(state(0, 0, baro_m=40.0), OK) is None
    first = tracker.update(state(1000, 1, baro_m=40.0), OK)
    assert first is not None
    assert first.alt_m == pytest.approx(0.0)
    assert first.corrected is True


def test_the_height_is_the_barometer_rise_less_the_room_pressure_change(tracker):
    """alt_m = (baro_m - b0) - (H(p) - H(p0)): a 1 m barometer rise is 1 m when
    the room's pressure holds, and about 0 m when the room's pressure fell by
    the 0.12 hPa that alone moves the barometer up 1 m."""
    take_off(tracker, baro_m=40.0)
    climbed = tracker.update(state(3100, 1, baro_m=41.0, h_cm=100), OK)
    assert climbed.alt_m == pytest.approx(1.0)
    weather = NodeReference(p_hpa=P0 - 0.12, ok=True)
    drifted = tracker.update(state(3200, 1, baro_m=41.0, h_cm=100), weather)
    assert drifted.alt_m == pytest.approx(0.0, abs=0.01)
    assert drifted.corrected is True


def test_a_node_that_is_not_ok_falls_back_to_the_drones_height(tracker):
    """While the node is not ok, the height is h_cm / 100, marked not corrected."""
    take_off(tracker)
    stale = NodeReference(p_hpa=P0, ok=False)
    fallback = tracker.update(state(3100, 1, baro_m=42.0, h_cm=130), stale)
    assert fallback.alt_m == pytest.approx(1.3)
    assert fallback.corrected is False
    back = tracker.update(state(3200, 1, baro_m=42.0, h_cm=130), OK)
    assert back.alt_m == pytest.approx(2.0)
    assert back.corrected is True


def test_no_node_reading_falls_back_to_the_drones_height(tracker):
    """With no node reading at all, the height is never corrected."""
    first = take_off(tracker, node=None)
    assert first.corrected is False
    later = tracker.update(state(3100, 1, baro_m=41.0, h_cm=90), None)
    assert later.alt_m == pytest.approx(0.9)
    assert later.corrected is False


@pytest.mark.parametrize("at_takeoff", [None, NodeReference(p_hpa=P0 + 0.5, ok=False)])
def test_a_node_not_ok_at_takeoff_corrects_from_when_it_is_ok(tracker, at_takeoff):
    """With no ok node at takeoff, the height is h_cm / 100 until the node is
    ok; its pressure then becomes p0, and the height is the barometer rise
    since takeoff less the room's change from then on."""
    take_off(tracker, baro_m=40.0, node=at_takeoff)
    waiting = tracker.update(state(3100, 1, baro_m=40.5, h_cm=60), at_takeoff)
    assert waiting.alt_m == pytest.approx(0.6)
    assert waiting.corrected is False
    first_ok = tracker.update(state(3200, 1, baro_m=41.0, h_cm=90), OK)
    assert first_ok.alt_m == pytest.approx(1.0)
    assert first_ok.corrected is True
    weather = NodeReference(p_hpa=P0 - 0.12, ok=True)
    drifted = tracker.update(state(3300, 1, baro_m=41.0, h_cm=90), weather)
    assert drifted.alt_m == pytest.approx(0.0, abs=0.01)


def test_a_timer_frozen_for_2_5_s_in_flight_is_a_landing(tracker):
    """Motor time frozen for 2.5 s or more means the motors are off: no more
    altitude, however the barometer and h swing, until the next takeoff."""
    take_off(tracker)
    assert tracker.update(state(3900, 1, baro_m=41.0, h_cm=100), OK) is not None
    assert tracker.update(state(4000, 2, baro_m=41.0, h_cm=100), OK) is not None
    assert tracker.update(state(6400, 2, baro_m=42.4, h_cm=240), OK) is not None
    assert tracker.update(state(6500, 2, baro_m=42.4, h_cm=240), OK) is None
    assert tracker.update(state(9000, 2, baro_m=37.0, h_cm=-90), OK) is None


def test_a_second_flight_takes_a_new_takeoff_point(tracker):
    """After a landing, the next takeoff measures from where it took off."""
    take_off(tracker, baro_m=40.0)
    tracker.update(state(6500, 1, baro_m=40.5), OK)  # landed: frozen since 3000
    for t in range(6600, 9600, 100):
        assert tracker.update(state(t, 1, baro_m=43.0), OK) is None
    second = tracker.update(state(9600, 2, baro_m=43.0), OK)
    assert second.alt_m == pytest.approx(0.0)


def test_the_ceiling_margin_is_the_room_left_above_the_drone(tracker):
    """ceiling_margin_m = ceiling - alt_m, so alt_m + ceiling_margin_m is the ceiling."""
    take_off(tracker, baro_m=40.0)
    altitude = tracker.update(state(3100, 1, baro_m=41.2), OK)
    assert altitude.ceiling_margin_m == pytest.approx(1.8)
    assert altitude.alt_m + altitude.ceiling_margin_m == pytest.approx(CEILING_M)


def test_the_alert_is_on_while_the_margin_is_under_0_5_m(tracker):
    """ceiling_alert is true while ceiling_margin_m is below 0.5 m; exactly 0.5 m is not."""
    take_off(tracker, baro_m=40.0)
    at_line = tracker.update(state(3100, 1, baro_m=42.5), OK)
    assert at_line.ceiling_margin_m == pytest.approx(0.5)
    assert at_line.ceiling_alert is False
    over = tracker.update(state(3200, 1, baro_m=42.51), OK)
    assert over.ceiling_alert is True
    above_ceiling = tracker.update(state(3300, 1, baro_m=43.2), OK)
    assert above_ceiling.ceiling_margin_m < 0
    assert above_ceiling.ceiling_alert is True


def test_the_alert_uses_the_fallback_height_too(tracker):
    """An uncorrected height still raises the alert: the ceiling matters either way."""
    take_off(tracker)
    near = tracker.update(state(3100, 1, h_cm=260), NodeReference(p_hpa=P0, ok=False))
    assert near.ceiling_alert is True
