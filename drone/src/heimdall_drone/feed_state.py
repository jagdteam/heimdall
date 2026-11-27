"""What the laptop shows of the server's feed right now: the node's state or
"server lost", the drone's height and whether it counts as corrected, and the
ceiling alert. It holds only what the server's checked messages said; the
laptop never works out a node state, a correction, or an alert of its own
(decision 0008 in the team brain).
"""

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from cryptography.hazmat.primitives.asymmetric import ec

from heimdall_drone.feed import Altitude, FeedChecker, NodeState, Rejected

log = logging.getLogger(__name__)

# The server sends each node's state every 5 s. With none valid for 15 s (3
# missed) the server is lost and heights show as not corrected.
SERVER_LOST_S = 15.0
# The server sends an altitude about 10 a second while the drone flies. A
# second without one (about 10 missed) means the drone is on the ground or the
# server has no drone state from it, so the height goes: long enough to ride
# out a lossy Wi-Fi hop, short enough that a landed drone's last height never
# lingers as if it were current.
ALTITUDE_WINDOW_S = 1.0
# The node and drone the demo watches (docs/data-schema.md, Conventions).
DEFAULT_NODE, DEFAULT_DRONE = "node-01", "tello-01"
# A drop is logged the first time of each reason and then every this many, so a
# flood of forged messages cannot flood the log.
LOG_EVERY = 100


@dataclass(frozen=True)
class ShownHeight:
    """The drone's height to show: metres above takeoff, whether it counts as
    corrected, the room left below the ceiling in m, and the server's ceiling
    alert."""

    alt_m: float
    corrected: bool
    ceiling_margin_m: float
    ceiling_alert: bool


@dataclass(frozen=True)
class Shown:
    """Everything to show at one moment. node_state is the server's latest word
    on the node (None while the server is lost); node_age_s is how old the
    node's newest reading was when the server said so; height is None while no
    altitude has come lately."""

    server_lost: bool
    node_state: str | None
    node_age_s: float | None
    height: ShownHeight | None


class FeedState:
    """The newest node state and altitude, each with when it arrived by the
    laptop's monotonic clock, in seconds. Times are passed in, so it needs no
    real clock. Not thread safe on its own; Feed adds the lock."""

    def __init__(self, node: str = DEFAULT_NODE, drone: str = DEFAULT_DRONE) -> None:
        """Watches one node and one drone; a message about any other is ignored."""
        self._node = node
        self._drone = drone
        self._node_state: tuple[NodeState, float] | None = None
        self._altitude: tuple[Altitude, float] | None = None

    def accept(self, message: NodeState | Altitude, now_s: float) -> None:
        """Takes a checked message that arrived at now_s."""
        if isinstance(message, NodeState) and message.node == self._node:
            self._node_state = (message, now_s)
        elif isinstance(message, Altitude) and message.drone == self._drone:
            self._altitude = (message, now_s)

    def shown(self, now_s: float) -> Shown:
        """What to show at now_s. A height counts as corrected only when the
        server's message says so, the node's state is ok, and the server is
        not lost; any other case shows it as not corrected."""
        lost = self._node_state is None or now_s - self._node_state[1] >= SERVER_LOST_S
        state = None if lost or self._node_state is None else self._node_state[0]
        return Shown(
            server_lost=lost,
            node_state=state.state if state else None,
            node_age_s=state.age_s if state else None,
            height=self._height(now_s, state),
        )

    def _height(self, now_s: float, state: NodeState | None) -> ShownHeight | None:
        """The latest altitude if one came within the window, else None."""
        if self._altitude is None or now_s - self._altitude[1] >= ALTITUDE_WINDOW_S:
            return None
        altitude = self._altitude[0]
        corrected = altitude.corrected and state is not None and state.state == "ok"
        return ShownHeight(
            altitude.alt_m, corrected, altitude.ceiling_margin_m, altitude.ceiling_alert
        )


class Feed:
    """The server's feed as the floor demo uses it: checks each message from
    the broker, keeps what it said, and answers what to show. on_message runs
    on the MQTT thread and shown on the display's, so a lock holds them apart."""

    def __init__(
        self,
        server_key: ec.EllipticCurvePublicKey,
        node: str = DEFAULT_NODE,
        drone: str = DEFAULT_DRONE,
        wall_ms: Callable[[], int] = lambda: time.time_ns() // 1_000_000,
        mono_s: Callable[[], float] = time.monotonic,
    ) -> None:
        """Checks against server_key. wall_ms is the laptop's UTC clock in ms
        (for the ts checks) and mono_s a clock that never steps (for the 15 s
        and 1 s windows); both can be replaced for a test."""
        self._checker = FeedChecker(server_key)
        self._state = FeedState(node, drone)
        self._wall_ms = wall_ms
        self._mono_s = mono_s
        self._lock = threading.Lock()

    def on_message(self, topic: str, payload: bytes) -> None:
        """Checks one message from the broker and keeps it, or drops and
        counts it. A drop is logged with its reason and never with the body,
        which for a failed signature is whatever a stranger chose to send."""
        with self._lock:
            result = self._checker.check(topic, payload, self._wall_ms())
            if isinstance(result, Rejected):
                count = self._checker.drops[result.reason]
                if count == 1 or count % LOG_EVERY == 0:
                    log.warning(
                        "dropped a message on %s: %s (%s), %d of this kind so far",
                        _printable(topic),
                        result.reason,
                        result.detail,
                        count,
                    )
                return
            self._state.accept(result, self._mono_s())

    def shown(self) -> Shown:
        """What to show now."""
        with self._lock:
            return self._state.shown(self._mono_s())

    def drops_total(self) -> int:
        """How many messages were dropped so far, for any reason."""
        with self._lock:
            return sum(self._checker.drops.values())


def _printable(text: str) -> str:
    """text with anything but printable ASCII shown as ?, so a stranger's topic
    cannot put control characters in the log."""
    return "".join(c if " " <= c <= "~" else "?" for c in text)[:80]
