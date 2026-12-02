"""The drone's altitude (docs/data-schema.md, Drone altitude): its barometer
rise since takeoff, less how far the room's pressure moved since then as the
node measured it, and how much room is left below the ceiling.

At takeoff, when the motor timer starts counting after being frozen, the
tracker keeps the drone's barometer as b0 and the node's pressure as p0. Then
alt_m = (baro_m - b0) - (H(p) - H(p0)), with p the node's newest pressure,
while the node is ok; otherwise h_cm / 100, marked not corrected. If the
node is not ok at takeoff, p0 is its pressure the first time it is ok in flight.
"""

from dataclasses import dataclass

# How long the motor timer must stay frozen to mean the motors are off, in ms.
MOTORS_OFF_AFTER_MS = 2500

# The Tello's tof_cm on the floor: it reads no lower.
ON_THE_FLOOR_CM = 10

# The standard atmosphere's sea-level pressure, which H(p) measures from.
SEA_LEVEL_HPA = 1013.25


@dataclass(frozen=True)
class DroneState:
    """One Tello state (docs/data-schema.md, Drone state): which drone, when
    the laptop received it in UTC ms, and the Tello's own values."""

    drone: str
    ts: int
    baro_m: float
    h_cm: int
    tof_cm: int
    bat_pct: int
    motor_s: int


@dataclass(frozen=True)
class NodeReference:
    """The node's newest accepted pressure, and whether the node is ok right
    now, the only state whose pressure the correction may use."""

    p_hpa: float
    ok: bool


@dataclass(frozen=True)
class Altitude:
    """The drone's height above its takeoff point, whether the node corrected
    it, the room left below the ceiling, and whether that is under the alert margin."""

    alt_m: float
    corrected: bool
    ceiling_margin_m: float
    ceiling_alert: bool


def pressure_height_m(p_hpa: float) -> float:
    """H(p): the standard atmosphere's height for pressure p_hpa, in metres.
    Only differences are used, so the standard sea level drops out."""
    return 44330.8 * (1 - (p_hpa / SEA_LEVEL_HPA) ** 0.190263)


class AltitudeTracker:
    """Follows one drone's states: finds each takeoff and landing from its
    motor timer, and works out its altitude in between."""

    def __init__(self, ceiling_m: float, alert_margin_m: float) -> None:
        """Measures against the given ceiling height and alert margin, in metres
        above the takeoff point (server settings, not message fields)."""
        self._ceiling_m = ceiling_m
        self._alert_margin_m = alert_margin_m
        self._motor_s: int | None = None
        self._motor_changed_ms = 0
        self._flying = False
        self._b0 = 0.0
        self._p0: float | None = None

    def update(self, state: DroneState, node: NodeReference | None) -> Altitude | None:
        """Takes the drone's next state, with the node's newest pressure and
        whether it is ok (None with no node reading), and returns the drone's
        altitude, or None while it is on the ground."""
        self._follow_motors(state, node)
        if not self._flying:
            return None
        if self._p0 is None and node is not None and node.ok:
            # The node was not ok at takeoff: correct from its first ok pressure on.
            self._p0 = node.p_hpa
        if self._p0 is not None and node is not None and node.ok:
            alt_m = (state.baro_m - self._b0) - (
                pressure_height_m(node.p_hpa) - pressure_height_m(self._p0)
            )
            corrected = True
        else:
            alt_m = state.h_cm / 100
            corrected = False
        margin = self._ceiling_m - alt_m
        return Altitude(alt_m, corrected, margin, margin < self._alert_margin_m)

    @property
    def flying(self) -> bool:
        """True from a takeoff until the motor timer has been frozen for 2.5 s."""
        return self._flying

    def _follow_motors(self, state: DroneState, node: NodeReference | None) -> None:
        """Takeoff is the motor timer moving after 2.5 s or more frozen: keep b0
        and, if the node is ok, p0. Landing is the timer frozen for 2.5 s in
        flight. A first state on the floor counts as frozen for 2.5 s already,
        so a takeoff just after the feed starts is not missed."""
        if self._motor_s is None:
            on_floor = state.tof_cm <= ON_THE_FLOOR_CM
            self._motor_s = state.motor_s
            self._motor_changed_ms = state.ts - (MOTORS_OFF_AFTER_MS if on_floor else 0)
            return
        frozen_ms = state.ts - self._motor_changed_ms
        if state.motor_s != self._motor_s:
            if not self._flying and frozen_ms >= MOTORS_OFF_AFTER_MS:
                self._flying = True
                self._b0 = state.baro_m
                self._p0 = node.p_hpa if node is not None and node.ok else None
            self._motor_s, self._motor_changed_ms = state.motor_s, state.ts
        elif self._flying and frozen_ms >= MOTORS_OFF_AFTER_MS:
            self._flying = False
