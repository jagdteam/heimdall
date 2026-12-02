"""Replays a recorded flight at real speed, as if the drone were flying now:
each logged Tello state becomes a drone state stamped now, is stored, and
gives the drone's altitude, corrected with the node's live pressure.

Until step 7 brings Gjallarhorn's live, signed drone state, this is how the
server gets drone states (server/README.md, Replay a recorded flight). It calls the
altitude code directly, in the server's own process, so it sees the node's
newest reading and state as the server has them.
"""

import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from heimdall_server.altitude import Altitude, AltitudeTracker, DroneState, NodeReference
from heimdall_server.flightlog import LoggedState, read_flight_log
from heimdall_server.settings import DroneSettings, InfluxSettings, SettingsError
from heimdall_server.store import Store, now_ms

# The drone a replayed flight is stored as: the schema's first and only drone.
DRONE_ID = "tello-01"

log = logging.getLogger(__name__)


class DroneWriter(Protocol):
    """Where drone states and altitudes go: the store."""

    def write_drone_state(self, state: DroneState) -> None:
        """Stores one drone state."""

    def write_drone_altitude(self, drone: str, ts: int, altitude: Altitude) -> None:
        """Stores one drone altitude at ts."""


@dataclass(frozen=True)
class ReplaySummary:
    """What a replay did: states stored, altitudes stored, how many of those
    were corrected by the node, and how many had the ceiling alert on."""

    states: int
    altitudes: int
    corrected: int
    alerts: int


class FlightReplay:
    """Replays one recorded flight for one drone."""

    def __init__(
        self,
        states: list[LoggedState],
        drone: str,
        tracker: AltitudeTracker,
        reference: Callable[[int], NodeReference | None],
        writer: DroneWriter,
        time_ms: Callable[[], int],
        wait: Callable[[float], bool],
        stop: threading.Event,
    ) -> None:
        """Replays the states as the given drone. reference(now_ms) gives the
        node's newest pressure and whether it is ok; time_ms() is the clock;
        wait(seconds) waits and returns True if the replay should stop."""
        self._states = states
        self._drone = drone
        self._tracker = tracker
        self._reference = reference
        self._writer = writer
        self._time_ms = time_ms
        self._wait = wait
        self._stop = stop

    def run(self) -> ReplaySummary:
        """Replays every state at its time, spaced as in the log, until the
        last or a stop, and returns what was done. A store failure is raised."""
        start_ms = self._time_ms()
        first = self._states[0].offset_ms
        states = altitudes = corrected = alerts = 0
        for logged in self._states:
            due_ms = start_ms + logged.offset_ms - first
            if states and (self._stop.is_set() or self._wait_until(due_ms)):
                break
            altitude = self._replay_one(logged, due_ms)
            states += 1
            if altitude is not None:
                altitudes += 1
                corrected += altitude.corrected
                alerts += altitude.ceiling_alert
        summary = ReplaySummary(states, altitudes, corrected, alerts)
        log.info(
            "replayed %d states of %s: %d altitudes, %d corrected by the node, %d with the "
            "ceiling alert on",
            summary.states,
            self._drone,
            summary.altitudes,
            summary.corrected,
            summary.alerts,
        )
        return summary

    def _wait_until(self, due_ms: int) -> bool:
        """Waits until due_ms, returning True if the replay was asked to stop."""
        delay_ms = due_ms - self._time_ms()
        return delay_ms > 0 and self._wait(delay_ms / 1000)

    def _replay_one(self, logged: LoggedState, ts: int) -> Altitude | None:
        """Turns one logged state into a drone state at ts, stores it, and stores
        its altitude when the drone is flying. Logs each takeoff and landing."""
        state = DroneState(
            drone=self._drone,
            ts=ts,
            baro_m=logged.baro_m,
            h_cm=logged.h_cm,
            tof_cm=logged.tof_cm,
            bat_pct=logged.bat_pct,
            motor_s=logged.motor_s,
        )
        was_flying = self._tracker.flying
        altitude = self._tracker.update(state, self._reference(ts))
        if self._tracker.flying != was_flying:
            log.info("%s %s", self._drone, "took off" if self._tracker.flying else "landed")
        self._writer.write_drone_state(state)
        if altitude is not None:
            self._writer.write_drone_altitude(self._drone, ts, altitude)
        return altitude


class ReplayThread(threading.Thread):
    """Runs a replay next to the server. A failure, such as a store that cannot
    write, ends it: the error is kept for the server to report, and
    on_failure asks the server to stop. Reaching the end leaves the server running."""

    def __init__(self, replay: FlightReplay, on_failure: Callable[[], None]) -> None:
        """Prepares the thread; it starts with start()."""
        super().__init__(name="flight-replay", daemon=True)
        self._replay = replay
        self._on_failure = on_failure
        self.error: Exception | None = None

    def run(self) -> None:
        """Runs the replay, keeping any error and asking the server to stop on one."""
        try:
            self._replay.run()
        except Exception as error:
            self.error = error
            self._on_failure()


@dataclass(frozen=True)
class ReplayPlan:
    """A flight to replay alongside the server: its logged states, the
    ceiling settings, and the InfluxDB to store the drone's points in."""

    states: list[LoggedState]
    drone: DroneSettings
    influx: InfluxSettings

    @classmethod
    def load(
        cls, env: Mapping[str, str], log_path: Path, from_s: float | None, to_s: float | None
    ) -> "ReplayPlan":
        """Reads the flight log's window and the settings a replay needs,
        raising SettingsError naming the setting or the log's broken line."""
        try:
            states = read_flight_log(log_path, from_s, to_s)
        except ValueError as error:
            raise SettingsError(f"--replay-flight: {error}") from error
        return cls(states, DroneSettings.from_env(env), InfluxSettings.from_env(env))

    def start(
        self, reference: Callable[[int], NodeReference | None], on_failure: Callable[[], None]
    ) -> "RunningReplay":
        """Starts the replay now, next to the server, as the drone tello-01."""
        return RunningReplay(self, reference, on_failure)


class RunningReplay:
    """A replay running next to the server, with its own connection to InfluxDB."""

    def __init__(
        self,
        plan: ReplayPlan,
        reference: Callable[[int], NodeReference | None],
        on_failure: Callable[[], None],
    ) -> None:
        """Opens the store and starts the replay thread."""
        self._store = Store(plan.influx)
        self._stop = threading.Event()
        tracker = AltitudeTracker(plan.drone.ceiling_m, plan.drone.alert_margin_m)
        flight = FlightReplay(
            plan.states,
            DRONE_ID,
            tracker,
            reference,
            self._store,
            now_ms,
            self._stop.wait,
            self._stop,
        )
        log.info(
            "replaying %d states as %s, ceiling %s m, alert margin %s m",
            len(plan.states),
            DRONE_ID,
            plan.drone.ceiling_m,
            plan.drone.alert_margin_m,
        )
        self._thread = ReplayThread(flight, on_failure)
        self._thread.start()

    def finish(self) -> Exception | None:
        """Stops the replay if it is still going, waits for it, closes the
        store, and returns the error that ended it, or None."""
        self._stop.set()
        self._thread.join()
        self._store.close()
        return self._thread.error
