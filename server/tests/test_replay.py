"""Tests of replaying a recorded flight at real speed: each logged Tello state
becomes a drone state now, spaced as in the log, is stored, and gives a drone
altitude from takeoff to landing, corrected with the node's live pressure."""

import logging
import threading

import pytest

from heimdall_server.altitude import Altitude, AltitudeTracker, DroneState, NodeReference
from heimdall_server.flightlog import LoggedState
from heimdall_server.replay import FlightReplay, ReplayThread
from heimdall_server.store import StoreError

START_MS = 1_794_212_345_000
P0 = 1009.842


def logged(offset_ms: int, motor_s: int, baro_m: float = 40.0, h_cm: int = 0) -> LoggedState:
    """A logged Tello state at offset_ms into the session."""
    return LoggedState(
        offset_ms=offset_ms, baro_m=baro_m, h_cm=h_cm, tof_cm=10, bat_pct=80, motor_s=motor_s
    )


# A short flight: 3 s on the ground, takeoff, a 1 m climb, and a landing.
FLIGHT = (
    [logged(1000 + t, 0) for t in range(0, 3000, 100)]
    + [logged(4000, 1), logged(4500, 1, baro_m=41.0, h_cm=100), logged(5000, 2, baro_m=41.0)]
    + [logged(5000 + t, 2, baro_m=40.0) for t in range(100, 2600, 100)]
)


class FakeClock:
    """A clock in UTC ms that moves only when the replay waits."""

    def __init__(self) -> None:
        """Starts at START_MS with nothing waited."""
        self.now = START_MS
        self.waits: list[float] = []

    def time_ms(self) -> int:
        """The time now."""
        return self.now

    def wait(self, seconds: float) -> bool:
        """Moves the clock on by seconds and says the replay was not stopped."""
        self.waits.append(seconds)
        self.now += round(seconds * 1000)
        return False


class Recorder:
    """Stands in for the store: keeps every drone state and altitude written."""

    def __init__(self) -> None:
        """Starts with nothing written."""
        self.states: list[DroneState] = []
        self.altitudes: list[tuple[str, int, Altitude]] = []

    def write_drone_state(self, state: DroneState) -> None:
        """Keeps a drone state."""
        self.states.append(state)

    def write_drone_altitude(self, drone: str, ts: int, altitude: Altitude) -> None:
        """Keeps a drone altitude."""
        self.altitudes.append((drone, ts, altitude))


def replay(states=FLIGHT, reference=lambda now: NodeReference(P0, True), clock=None, stop=None):
    """Replays the states with a fake clock and returns the recorder and the summary."""
    clock = clock or FakeClock()
    recorder = Recorder()
    flight = FlightReplay(
        states,
        drone="tello-01",
        tracker=AltitudeTracker(ceiling_m=3.0, alert_margin_m=0.5),
        reference=reference,
        writer=recorder,
        time_ms=clock.time_ms,
        wait=clock.wait,
        stop=stop or threading.Event(),
    )
    return recorder, flight.run()


def test_each_logged_state_is_stored_as_a_drone_state_now_spaced_as_logged():
    """The replay starts now: every state keeps its spacing from the first, and is stored."""
    recorder, summary = replay()
    assert len(recorder.states) == len(FLIGHT) == summary.states
    assert recorder.states[0].ts == START_MS
    assert recorder.states[-1].ts == START_MS + FLIGHT[-1].offset_ms - FLIGHT[0].offset_ms
    assert {state.drone for state in recorder.states} == {"tello-01"}


def test_the_replay_runs_at_real_speed():
    """It waits between states as the log did, so the whole flight takes as long as it did."""
    clock = FakeClock()
    replay(clock=clock)
    assert sum(clock.waits) == pytest.approx((FLIGHT[-1].offset_ms - FLIGHT[0].offset_ms) / 1000)


def test_altitudes_are_written_from_takeoff_until_landing():
    """Only the flying states give a drone altitude, corrected while the node is ok."""
    recorder, summary = replay()
    heights = [round(altitude.alt_m, 2) for _, _, altitude in recorder.altitudes]
    assert heights[:3] == [0.0, 1.0, 1.0]
    assert all(altitude.corrected for _, _, altitude in recorder.altitudes)
    assert summary.altitudes == len(recorder.altitudes)
    assert summary.corrected == summary.altitudes


def test_the_node_pressure_is_asked_for_at_each_state_time():
    """The correction uses the node's newest pressure at the moment of each state."""
    asked: list[int] = []

    def reference(now_ms: int) -> NodeReference:
        asked.append(now_ms)
        return NodeReference(P0, True)

    recorder, _ = replay(reference=reference)
    assert asked == [state.ts for state in recorder.states]


def test_without_an_ok_node_the_flight_is_not_corrected():
    """With the node not ok, every altitude is the drone's own height, marked not corrected."""
    recorder, summary = replay(reference=lambda now: NodeReference(P0, False))
    assert recorder.altitudes
    assert not any(altitude.corrected for _, _, altitude in recorder.altitudes)
    assert summary.corrected == 0


def test_takeoff_and_landing_are_logged(caplog):
    """The log says when the replayed drone took off and landed, and the replay's totals."""
    with caplog.at_level(logging.INFO):
        replay()
    text = caplog.text
    assert "tello-01 took off" in text
    assert "tello-01 landed" in text
    assert "replayed" in text


def test_stopping_ends_the_replay_early():
    """A stop request ends the replay at its next wait."""
    stop = threading.Event()
    stop.set()
    recorder, summary = replay(stop=stop)
    assert summary.states == len(recorder.states) == 1


class BrokenStore(Recorder):
    """A store that refuses every write, as when InfluxDB is down."""

    def write_drone_state(self, state: DroneState) -> None:
        """Fails as the store does when InfluxDB cannot take a point."""
        raise StoreError("could not write drone_state to InfluxDB at http://localhost:8086")


def test_a_replay_that_fails_stops_the_server_and_keeps_the_error():
    """A store failure ends the replay thread, keeps the error to report, and
    asks the server to stop rather than replaying on without storing."""
    stopped = threading.Event()
    clock = FakeClock()
    flight = FlightReplay(
        FLIGHT,
        drone="tello-01",
        tracker=AltitudeTracker(ceiling_m=3.0, alert_margin_m=0.5),
        reference=lambda now: NodeReference(P0, True),
        writer=BrokenStore(),
        time_ms=clock.time_ms,
        wait=clock.wait,
        stop=threading.Event(),
    )
    thread = ReplayThread(flight, on_failure=stopped.set)
    thread.start()
    thread.join(timeout=5)
    assert stopped.is_set()
    assert isinstance(thread.error, StoreError)


def test_a_replay_that_finishes_leaves_the_server_running():
    """A replay that reaches the end of its flight does not stop the server."""
    stopped = threading.Event()
    clock = FakeClock()
    flight = FlightReplay(
        FLIGHT,
        drone="tello-01",
        tracker=AltitudeTracker(ceiling_m=3.0, alert_margin_m=0.5),
        reference=lambda now: NodeReference(P0, True),
        writer=Recorder(),
        time_ms=clock.time_ms,
        wait=clock.wait,
        stop=threading.Event(),
    )
    thread = ReplayThread(flight, on_failure=stopped.set)
    thread.start()
    thread.join(timeout=5)
    assert not stopped.is_set()
    assert thread.error is None
