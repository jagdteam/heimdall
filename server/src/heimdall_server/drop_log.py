"""Counts and logs every dropped live drone state. Drone states come about 10
a second, so a laptop whose every state is dropped, as with its clock off by
more than 5 s or stuck, would print 10 warning lines a second. Each drone
and reason is logged on its first drop and then at most once every
LOG_EVERY_S seconds, with the count so far, so every drop is still counted
and seen in the next line.
"""

import logging
import threading
import time
from collections import Counter
from collections.abc import Callable

# The least time between two log lines for the same drone and reason, in seconds.
LOG_EVERY_S = 10.0

log = logging.getLogger("heimdall_server.live_drone")


class DropLog:
    """Every drop of a live drone state so far, by drone and reason. Safe to
    use from several threads: paho's counts full queue drops, the feed's the rest."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Times its log lines with clock, in seconds."""
        self._clock = clock
        self._counts: Counter[tuple[str, str]] = Counter()
        self._logged_at: dict[tuple[str, str], float] = {}
        self._lock = threading.Lock()

    def drop(self, drone: str, reason: str, detail: str) -> None:
        """Counts one dropped state, and logs it with the count so far unless
        a line for the same drone and reason went out under LOG_EVERY_S ago."""
        key = (drone, str(reason))
        now = self._clock()
        with self._lock:
            self._counts[key] += 1
            count = self._counts[key]
            last = self._logged_at.get(key)
            if last is not None and now - last < LOG_EVERY_S:
                return
            self._logged_at[key] = now
        log.warning(
            "dropped a drone state from %s: %s (%s; %d %s from it so far)",
            drone,
            key[1],
            detail,
            count,
            key[1],
        )

    def count(self, drone: str, reason: str) -> int:
        """How many states from the drone were dropped for the reason since the start."""
        with self._lock:
            return self._counts[(drone, str(reason))]
