"""The live drone state from the drone laptop (docs/data-schema.md, Drone
state): each signed state on heimdall/v1/drone/+/state is checked
(drone_checks.py), every drop is counted and logged with its reason, and each
accepted state is followed and stored with its altitude by the same code as
a replayed flight (drone_flight.py).

The subscriber hands each state over on paho's thread, so receive() only
stamps it with the server clock and queues it; a thread of its own checks
and stores it, so a slow InfluxDB never holds up the node's readings. A
drone state is live only: one InfluxDB could not take is logged and not
tried again, since the next comes 100 ms later.
"""

import logging
import queue
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from heimdall_server.altitude import AltitudeTracker, NodeReference
from heimdall_server.checks import UNKNOWN_NODE, NodeKeys
from heimdall_server.drone_checks import STATE_TOPIC, DroneAccepted, DroneChecker, DroneRejected
from heimdall_server.drone_flight import Announce, DroneFlight, DroneWriter
from heimdall_server.drop_log import DropLog
from heimdall_server.settings import DroneSettings, InfluxSettings, SettingsError
from heimdall_server.store import Store, StoreError, now_ms

# The setting naming the laptop's public key file; empty or unset means no live drone.
KEY_SETTING = "DRONE_PUBLIC_KEY_PATH"

# How many received states may wait for the feed thread: 5 s at 10 a second.
# One that waited longer would be over 5 s old, so a full queue drops the next.
QUEUE_LIMIT = 50

# The reason a state dropped because the queue was full is counted under.
QUEUE_FULL = "queue_full"

# How often the feed thread checks whether to stop, in seconds.
POLL_SECONDS = 0.2

log = logging.getLogger(__name__)


class DroneFeed:
    """Checks each received drone state, counts each drop, and follows and
    stores each accepted state, one flight per drone."""

    def __init__(
        self,
        checker: DroneChecker,
        settings: DroneSettings,
        reference: Callable[[int], NodeReference | None],
        writer: DroneWriter,
        announce: Announce | None = None,
    ) -> None:
        """Checks with checker, measures against the settings' ceiling and alert
        margin, corrects with reference(ts), the node's newest pressure and
        whether it is ok, stores with writer, and hands each altitude to
        announce for the drone laptop."""
        self._announce = announce
        self._checker = checker
        self._settings = settings
        self._reference = reference
        self._writer = writer
        self._flights: dict[str, DroneFlight] = {}
        self._drops = DropLog()
        self._inbox: queue.Queue[tuple[str, bytes, int]] = queue.Queue(maxsize=QUEUE_LIMIT)

    def receive(self, topic: str, payload: bytes) -> None:
        """Queues one received message, stamped with the server clock now, so
        the time check sees when it arrived, not when the feed thread got to it."""
        try:
            self._inbox.put_nowait((topic, payload, now_ms()))
        except queue.Full:
            match = STATE_TOPIC.fullmatch(topic)
            # Counted against a drone with a key only, so no topic adds a count of its own.
            known = match is not None and match.group(1) in self._checker.drones
            drone = match.group(1) if known else UNKNOWN_NODE
            self._drops.drop(drone, QUEUE_FULL, "the drone state queue is full")

    def run(self, stopping: threading.Event) -> None:
        """Handles each queued message in arrival order until stopping is set."""
        while not stopping.is_set():
            try:
                item = self._inbox.get(timeout=POLL_SECONDS)
            except queue.Empty:
                continue
            self.handle(*item)

    def handle(self, topic: str, payload: bytes, at_ms: int) -> DroneAccepted | DroneRejected:
        """Checks one message received at at_ms, then counts and logs a drop, or
        records, follows, and stores an accepted state, and returns which."""
        result = self._checker.check(topic, payload, at_ms)
        if isinstance(result, DroneRejected):
            self._drops.drop(result.drone, result.reason, result.detail)
            return result
        state = result.state
        self._checker.accepted(state)
        try:
            self._flight(state.drone).take(state)
        except StoreError as error:
            log.error("%s; a drone state is live, so it is not tried again", error)
        return result

    def drops(self, drone: str, reason: str) -> int:
        """How many states from the drone were dropped for the reason since the start."""
        return self._drops.count(drone, reason)

    def _flight(self, drone: str) -> DroneFlight:
        """The drone's flight, started the first time it sends an accepted state."""
        if drone not in self._flights:
            tracker = AltitudeTracker(self._settings.ceiling_m, self._settings.alert_margin_m)
            flight = DroneFlight(drone, tracker, self._reference, self._writer, self._announce)
            self._flights[drone] = flight
        return self._flights[drone]


@dataclass(frozen=True)
class LiveDronePlan:
    """The live drone feed's settings: the laptop's public key, the ceiling
    settings, and the InfluxDB to store the drone's points in."""

    keys: NodeKeys
    drone: DroneSettings
    influx: InfluxSettings

    @classmethod
    def load(cls, env: Mapping[str, str], base_dir: Path) -> "LiveDronePlan | None":
        """Reads the settings, or returns None when DRONE_PUBLIC_KEY_PATH is
        empty or unset. A relative key path is taken from base_dir, the .env
        file's folder. Raises SettingsError naming the setting that is refused."""
        text = env.get(KEY_SETTING) or ""
        if not text:
            return None
        path = Path(text) if Path(text).is_absolute() else base_dir / text
        try:
            keys = NodeKeys.from_file(path)
        except ValueError as error:
            raise SettingsError(f"{KEY_SETTING}: {error}") from error
        return cls(keys, DroneSettings.from_env(env), InfluxSettings.from_env(env))

    def open(
        self, reference: Callable[[int], NodeReference | None], announce: Announce | None = None
    ) -> "RunningLiveDrone":
        """Opens the feed, ready to receive, handing each altitude to announce
        for the drone laptop; its thread starts with start()."""
        return RunningLiveDrone(self, reference, announce)


class RunningLiveDrone:
    """The live drone feed next to the server, with its own connection to
    InfluxDB and its own thread. An unexpected failure ends it: the error is
    kept for the server to report, and on_failure asks the server to stop."""

    def __init__(
        self,
        plan: LiveDronePlan,
        reference: Callable[[int], NodeReference | None],
        announce: Announce | None = None,
    ):
        """Opens the store and the feed."""
        self._store = Store(plan.influx)
        checker = DroneChecker(plan.keys)
        self._feed = DroneFeed(checker, plan.drone, reference, self._store, announce)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.error: Exception | None = None
        log.info(
            "checking live drone state from %s, ceiling %s m, alert margin %s m",
            ", ".join(plan.keys.nodes),
            plan.drone.ceiling_m,
            plan.drone.alert_margin_m,
        )

    def receive(self, topic: str, payload: bytes) -> None:
        """Queues one received drone state for the feed thread."""
        self._feed.receive(topic, payload)

    def start(self, on_failure: Callable[[], None]) -> None:
        """Starts the feed thread."""

        def run() -> None:
            """Runs the feed, keeping any error and asking the server to stop on one."""
            try:
                self._feed.run(self._stop)
            except Exception as error:
                self.error = error
                on_failure()

        self._thread = threading.Thread(target=run, name="live-drone", daemon=True)
        self._thread.start()

    def finish(self) -> Exception | None:
        """Stops the feed thread, waits for it, closes the store, and returns
        the error that ended it, or None."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        self._store.close()
        return self.error
