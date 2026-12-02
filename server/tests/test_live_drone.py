"""Tests of the live drone feed (docs/data-schema.md, Drone state and Drone
altitude): each signed state from the laptop is checked, every drop counted
with its reason, and each accepted state stored with its altitude, corrected
with the node's pressure only while the node is ok. No broker or InfluxDB:
the store is a recorder and the node is the server's own memory of it."""

import logging
import threading
import time

import pytest

from heimdall_server.altitude import Altitude, DroneState, pressure_height_m
from heimdall_server.checks import NodeKeys, Reason
from heimdall_server.drone_checks import DroneAccepted, DroneChecker
from heimdall_server.live_drone import DroneFeed
from heimdall_server.nodes import Nodes
from heimdall_server.settings import DroneSettings
from heimdall_server.store import StoreError
from tests.fake_drone import FakeDrone
from tests.influxdb_setup import reading

TOPIC = "heimdall/v1/drone/tello-01/state"
START = 1_794_212_340_000
P0 = 1009.842

# Hand-worked heights (docs/data-schema.md, Drone altitude):
# H(p) = 44330.8 * (1 - (p / 1013.25) ** 0.190263)
#   H(1009.842) = 44330.8 * 0.00064081 = 28.4076 m
#   H(1009.742) = 44330.8 * 0.00065964 = 29.2424 m
# The room's pressure fell 0.1 hPa, which reads as the room rising 0.8347 m,
# so a 1.5 m barometer rise is a true climb of 1.5 - 0.8347 = 0.6653 m, and
# 3.0 - 0.6653 = 2.3347 m is left below a 3 m ceiling.
H_P0 = 28.4076
H_P = 29.2424
TRUE_CLIMB_M = 0.6653
MARGIN_M = 2.3347


class Recorder:
    """Stands in for the store: keeps every drone state and altitude written,
    and fails each write while failing is set."""

    def __init__(self) -> None:
        """Starts with nothing written and every write working."""
        self.states: list[DroneState] = []
        self.altitudes: list[Altitude] = []
        self.failing = False

    def write_drone_state(self, state: DroneState) -> None:
        """Keeps a drone state, or raises StoreError while failing."""
        if self.failing:
            raise StoreError("could not write drone_state to InfluxDB at test: down")
        self.states.append(state)

    def write_drone_altitude(self, drone: str, ts: int, altitude: Altitude) -> None:
        """Keeps a drone altitude."""
        self.altitudes.append(altitude)


class Flight:
    """Sends a fake drone's signed states to a feed, each stamped at a clock
    that moves only when the test moves it, and checked at that same time."""

    def __init__(self, feed: DroneFeed, drone: FakeDrone) -> None:
        """Starts the clock at START with the motors off."""
        self.feed = feed
        self.drone = drone
        self.now = START
        self.motor_s = 0

    def send(self, baro_m: float = 40.0, h_cm: int = 0, step_ms: int = 100):
        """Moves the clock on and sends one state at it with the current motor time."""
        self.now += step_ms
        message = self.drone.sign(self.drone.state_body(self.motor_s, baro_m, h_cm, ts=self.now))
        return self.feed.handle(TOPIC, message.encode(), self.now)

    def take_off(self, baro_m: float = 40.0) -> None:
        """3 s with the motor timer frozen, then the first state with it counting."""
        for _ in range(30):
            self.send(baro_m)
        self.motor_s = 1
        self.send(baro_m)

    def fly_for(self, seconds: int, baro_m: float = 40.0, h_cm: int = 0) -> None:
        """Keeps flying, one state a second with the motor timer counting."""
        for _ in range(seconds):
            self.motor_s += 1
            self.send(baro_m, h_cm, step_ms=1000)


@pytest.fixture
def drone() -> FakeDrone:
    """A fake tello-01 laptop with a fresh key."""
    return FakeDrone()


@pytest.fixture
def nodes() -> Nodes:
    """The server's memory of the node, with an ok reading at START."""
    remembered = Nodes()
    remembered.accepted(reading("node-01", seq=1, ts=START, p_hpa=P0))
    return remembered


@pytest.fixture
def recorder() -> Recorder:
    """Where the feed stores drone states and altitudes."""
    return Recorder()


@pytest.fixture
def feed(drone, nodes, recorder) -> DroneFeed:
    """A feed for tello-01's key, a 3 m ceiling with a 0.5 m alert margin, and node-01."""
    return DroneFeed(
        DroneChecker(NodeKeys({"tello-01": drone.public_key})),
        DroneSettings(ceiling_m=3.0, alert_margin_m=0.5),
        lambda at: nodes.reference("node-01", at),
        recorder,
    )


@pytest.fixture
def flight(feed, drone) -> Flight:
    """The fake drone flying into the feed."""
    return Flight(feed, drone)


def test_hand_worked_pressure_heights():
    """The hand-worked H(p) values the tests below rely on."""
    assert pressure_height_m(P0) == pytest.approx(H_P0, abs=1e-4)
    assert pressure_height_m(P0 - 0.1) == pytest.approx(H_P, abs=1e-4)


def test_every_accepted_state_is_stored_and_no_altitude_before_takeoff(flight, recorder):
    """On the ground each state is stored as drone_state, with no altitude."""
    for _ in range(10):
        assert isinstance(flight.send(), DroneAccepted)
    assert len(recorder.states) == 10
    assert recorder.altitudes == []


def test_takeoff_keeps_b0_and_p0_so_the_first_height_is_zero(flight, recorder):
    """The motor timer counting after 3 s frozen is the takeoff: its barometer
    and the node's pressure become b0 and p0, so the first height is 0 m."""
    flight.take_off(baro_m=40.0)
    [first] = recorder.altitudes
    assert first == Altitude(alt_m=0.0, corrected=True, ceiling_margin_m=3.0, ceiling_alert=False)


def test_the_height_is_the_barometer_rise_less_the_room_pressure_change(flight, recorder, nodes):
    """alt_m = (baro_m - b0) - (H(p) - H(p0)): the node's 0.1 hPa fall, worked
    by hand above, takes 0.8347 m off a 1.5 m barometer rise."""
    flight.take_off(baro_m=40.0)
    nodes.accepted(reading("node-01", seq=2, ts=flight.now, p_hpa=P0 - 0.1))
    flight.fly_for(1, baro_m=41.5, h_cm=150)
    last = recorder.altitudes[-1]
    assert last.corrected is True
    assert last.alt_m == pytest.approx(TRUE_CLIMB_M, abs=1e-4)
    assert last.ceiling_margin_m == pytest.approx(MARGIN_M, abs=1e-4)
    assert last.ceiling_alert is False


def test_the_ceiling_alert_is_on_within_the_margin(flight, recorder):
    """2.6 m up under a 3 m ceiling leaves 0.4 m, under the 0.5 m margin."""
    flight.take_off(baro_m=40.0)
    flight.fly_for(1, baro_m=42.6, h_cm=260)
    last = recorder.altitudes[-1]
    assert last.ceiling_margin_m == pytest.approx(0.4)
    assert last.ceiling_alert is True


def make_rejecting(nodes: Nodes, at: int) -> None:
    """A message from the node dropped just now."""
    nodes.dropped("node-01", "bad_signature", at)


def make_tamper(nodes: Nodes, at: int) -> None:
    """The node's newest reading says it was moved."""
    nodes.accepted(reading("node-01", seq=9, ts=at, p_hpa=P0, tamper=True))


def make_stale(nodes: Nodes, at: int) -> None:
    """The node's newest reading is 20 s old."""
    nodes.accepted(reading("node-01", seq=9, ts=at - 20_000, p_hpa=P0))


def make_unarmed(nodes: Nodes, at: int) -> None:
    """The node's newest reading says it is not armed."""
    nodes.accepted(reading("node-01", seq=9, ts=at, p_hpa=P0, armed=False, tilt_deg=None))


NOT_OK = {
    "rejecting": make_rejecting,
    "tamper": make_tamper,
    "stale": make_stale,
    "unarmed": make_unarmed,
}


@pytest.mark.parametrize("state", NOT_OK)
def test_a_node_not_ok_in_flight_falls_back_to_h_cm_uncorrected(flight, recorder, nodes, state):
    """Once the node is not ok, the height is the drone's own h_cm / 100,
    marked not corrected, and the ceiling margin is measured from it."""
    flight.take_off(baro_m=40.0)
    NOT_OK[state](nodes, flight.now + 1000)
    flight.fly_for(1, baro_m=41.5, h_cm=150)
    assert str(nodes.state("node-01", flight.now)) == state
    last = recorder.altitudes[-1]
    assert last == Altitude(alt_m=1.5, corrected=False, ceiling_margin_m=1.5, ceiling_alert=False)


@pytest.mark.parametrize("state", NOT_OK)
def test_a_node_not_ok_at_takeoff_leaves_the_flight_uncorrected(flight, recorder, nodes, state):
    """With no ok node at takeoff, or after it, there is no p0: every height is h_cm / 100."""
    NOT_OK[state](nodes, START + 3000)
    flight.take_off(baro_m=40.0)
    flight.fly_for(1, baro_m=41.5, h_cm=150)
    assert all(altitude.corrected is False for altitude in recorder.altitudes)
    assert recorder.altitudes[-1].alt_m == pytest.approx(1.5)


def test_with_no_node_reading_at_all_the_height_is_uncorrected(drone, recorder):
    """A node the server has never heard from is stale: no correction."""
    feed = DroneFeed(
        DroneChecker(NodeKeys({"tello-01": drone.public_key})),
        DroneSettings(ceiling_m=3.0, alert_margin_m=0.5),
        lambda at: None,
        recorder,
    )
    flight = Flight(feed, drone)
    flight.take_off()
    flight.fly_for(1, baro_m=41.0, h_cm=100)
    assert [altitude.corrected for altitude in recorder.altitudes] == [False, False]


def test_each_drop_is_counted_and_logged_with_its_reason(flight, feed, recorder, caplog):
    """A state signed by another key is dropped, counted, and logged, and
    nothing is stored. The second within 10 s is counted but not logged."""
    other = FakeDrone()
    message = other.sign(other.state_body(1, 40.0, 0, ts=START)).encode()
    with caplog.at_level(logging.WARNING):
        feed.handle(TOPIC, message, START)
        feed.handle(TOPIC, message, START)
    assert feed.drops("tello-01", Reason.BAD_SIGNATURE) == 2
    assert "dropped a drone state from tello-01: bad_signature" in caplog.text
    assert "1 bad_signature from it so far" in caplog.text
    assert caplog.text.count("dropped a drone state") == 1
    assert recorder.states == []


def test_a_replayed_state_is_dropped_and_counted(flight, feed, drone):
    """The same signed state sent twice is accepted once, then dropped as replay."""
    message = drone.sign(drone.state_body(0, 40.0, 0, ts=START)).encode()
    feed.handle(TOPIC, message, START)
    feed.handle(TOPIC, message, START)
    assert feed.drops("tello-01", Reason.REPLAY) == 1


def test_a_store_failure_is_logged_and_the_feed_goes_on(flight, recorder, caplog):
    """InfluxDB down loses that state's points, logged, and the next state is
    still checked and stored: a live state cannot wait for a retry."""
    recorder.failing = True
    with caplog.at_level(logging.ERROR):
        assert isinstance(flight.send(), DroneAccepted)
    assert "could not write drone_state" in caplog.text
    recorder.failing = False
    assert isinstance(flight.send(), DroneAccepted)
    assert len(recorder.states) == 1


def test_received_states_are_handled_on_the_feed_thread(feed, drone, recorder):
    """receive() only queues; run() checks and stores each one, until stopping."""
    stopping = threading.Event()
    worker = threading.Thread(target=feed.run, args=(stopping,), daemon=True)
    worker.start()
    for _ in range(3):
        now = time.time_ns() // 1_000_000
        feed.receive(TOPIC, drone.sign(drone.state_body(0, 40.0, 0, ts=now)).encode())
        time.sleep(0.01)
    deadline = time.monotonic() + 5
    while len(recorder.states) < 3 and time.monotonic() < deadline:
        time.sleep(0.01)
    stopping.set()
    worker.join(timeout=5)
    assert len(recorder.states) == 3
    assert not worker.is_alive()


def test_a_second_takeoff_starts_a_new_flight_from_where_it_took_off(flight, recorder, caplog):
    """After a landing, the next takeoff keeps a new b0: its first height is 0 m again."""
    with caplog.at_level(logging.INFO):
        flight.take_off(baro_m=40.0)
        flight.fly_for(2, baro_m=41.0, h_cm=100)
        flight.take_off(baro_m=43.0)
    assert caplog.text.count("tello-01 took off") == 2
    assert "tello-01 landed" in caplog.text
    assert recorder.altitudes[-1].alt_m == pytest.approx(0.0)
    assert recorder.altitudes[-1].corrected is True
