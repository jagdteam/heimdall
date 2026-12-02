"""One drone's flight as the server follows it, from replayed states
(replay.py) or live signed ones (live_drone.py) alike: each state's altitude
comes from the same AltitudeTracker (altitude.py), corrected with the node's
newest pressure while the node is ok, and the state and altitude are stored.
"""

import logging
from collections.abc import Callable
from typing import Protocol

from heimdall_server.altitude import Altitude, AltitudeTracker, DroneState, NodeReference

log = logging.getLogger(__name__)


class DroneWriter(Protocol):
    """Where drone states and altitudes go: the store."""

    def write_drone_state(self, state: DroneState) -> None:
        """Stores one drone state."""

    def write_drone_altitude(self, drone: str, ts: int, altitude: Altitude) -> None:
        """Stores one drone altitude at ts."""


class DroneFlight:
    """Follows one drone: works out each state's altitude, logs each takeoff
    and landing, and stores the state and, while flying, its altitude."""

    def __init__(
        self,
        drone: str,
        tracker: AltitudeTracker,
        reference: Callable[[int], NodeReference | None],
        writer: DroneWriter,
    ) -> None:
        """Follows the given drone with its own tracker. reference(ts) gives the
        node's newest pressure and whether the node is ok at ts."""
        self._drone = drone
        self._tracker = tracker
        self._reference = reference
        self._writer = writer

    def take(self, state: DroneState) -> Altitude | None:
        """Takes the drone's next state, stores it and its altitude, and returns
        the altitude, or None on the ground. A store failure is raised, after
        the tracker has taken the state, so the flight is followed either way."""
        was_flying = self._tracker.flying
        altitude = self._tracker.update(state, self._reference(state.ts))
        if self._tracker.flying != was_flying:
            log.info("%s %s", self._drone, "took off" if self._tracker.flying else "landed")
        self._writer.write_drone_state(state)
        if altitude is not None:
            self._writer.write_drone_altitude(self._drone, state.ts, altitude)
        return altitude
