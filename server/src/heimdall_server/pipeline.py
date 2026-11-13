"""The server's path for each received reading (decision 0016 in the team
brain): check it once, store what the check decided in InfluxDB, and only then
let the subscriber confirm it to the broker. While InfluxDB is down, the
reading waits here, tried again every few seconds with each failure logged,
and the broker holds everything behind it.

The checks are HMDL-28's (docs/data-schema.md, Server checks). They are pure:
given the topic, the payload, the node's position, and the time, they return a
Reading to store or a Reject. The pipeline keeps each node's position, read
back from InfluxDB on its first message, so the checks never touch the store.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, TypeVar

from heimdall_server.store import NODE_ID, NodePosition, Reading, StoreError, now_ms
from heimdall_server.subscriber import NotStored

# How long to wait before trying InfluxDB again, in seconds.
RETRY_SECONDS = 5.0

# Why a message is dropped, in the order the checks run (docs/data-schema.md, Server checks).
REASONS = (
    "unknown_id",
    "malformed",
    "bad_signature",
    "bad_body",
    "duplicate",
    "replay",
    "bad_time",
)

log = logging.getLogger(__name__)

T = TypeVar("T")


@dataclass(frozen=True)
class Reject:
    """A message the checks dropped: the node it is stored under ("unknown"
    when the topic's id has no key) and the reason, one of REASONS."""

    node: str
    reason: str

    def __post_init__(self) -> None:
        """Refuses a reason the schema does not name, so a typo never becomes a new series."""
        if self.reason not in REASONS:
            raise ValueError(f"reason must be one of {', '.join(REASONS)}, not {self.reason!r}")


# The checks: the topic, the payload, the node's position, and the time now in
# UTC milliseconds, to a Reading to store or a Reject. They never raise: a
# message they cannot read is Reject(node, "bad_body"), since an error stops
# the server and leaves the message first in line for the next start.
Check = Callable[[str, bytes, NodePosition, int], Reading | Reject]


class ReadingStore(Protocol):
    """What the pipeline needs from store.Store."""

    def position(self, node: str) -> NodePosition:
        """Where the node left off."""
        ...

    def write_reading(self, reading: Reading) -> None:
        """Stores one accepted reading."""
        ...

    def write_reject(self, node: str, reason: str) -> None:
        """Stores one dropped message."""
        ...


def topic_node(topic: str) -> str:
    """The node id in a reading topic, heimdall/v1/node/<node>/reading, or ""
    when the topic has another shape."""
    parts = topic.split("/")
    if len(parts) == 5 and parts[:3] == ["heimdall", "v1", "node"] and parts[4] == "reading":
        return parts[3]
    return ""


class ReadingPipeline:
    """Checks each message, stores the result, and keeps every node's
    position. handle() is called by one thread at a time, the subscriber's worker."""

    def __init__(
        self,
        store: ReadingStore,
        check: Check,
        stopping: threading.Event,
        retry_seconds: float = RETRY_SECONDS,
    ) -> None:
        """Prepares the pipeline. stopping is set when the server starts to
        stop, which ends any wait for InfluxDB at once."""
        self._store = store
        self._check = check
        self._stopping = stopping
        self._retry_seconds = retry_seconds
        self._positions: dict[str, NodePosition] = {}

    def handle(self, topic: str, payload: bytes) -> None:
        """Checks one message and returns once what the check decided is
        stored, so the subscriber may confirm it. Raises NotStored when the
        server stops first."""
        position = self._position(topic_node(topic))
        result = self._check(topic, payload, position, now_ms())
        if isinstance(result, Reject):
            self._retrying(lambda: self._store.write_reject(result.node, result.reason))
            # A duplicate is normal after the broker sends a reading again.
            level = logging.INFO if result.reason == "duplicate" else logging.WARNING
            log.log(level, "dropped a message from %s: %s", result.node, result.reason)
            return
        self._retrying(lambda: self._store.write_reading(result))
        self._accepted(result, position)

    def _position(self, node: str) -> NodePosition:
        """The node's last accepted (boot, seq) and latest reset: kept from its
        last message, or read back from InfluxDB on its first. An id the schema
        does not allow has none, and is never sent to InfluxDB."""
        if not NODE_ID.fullmatch(node):
            return NodePosition(last=None, reset_ms=None)
        if node not in self._positions:
            self._positions[node] = self._retrying(lambda: self._store.position(node))
        return self._positions[node]

    def _accepted(self, reading: Reading, before: NodePosition) -> None:
        """Makes the reading the node's last accepted, and logs a new boot or a
        gap in seq within one boot: readings the node skipped (decision 0017)."""
        self._positions[reading.node] = NodePosition(
            last=(reading.boot, reading.seq), reset_ms=before.reset_ms
        )
        if before.last is None:
            return
        boot, seq = before.last
        if reading.boot > boot:
            log.info(
                "%s started boot %d (was boot %d, last seq %d)",
                reading.node,
                reading.boot,
                boot,
                seq,
            )
        elif reading.boot == boot and reading.seq > seq + 1:
            first, last = seq + 1, reading.seq - 1
            if first == last:
                missed = f"seq {first} missed (1 reading)"
            else:
                missed = f"seq {first} to {last} missed ({last - first + 1} readings)"
            log.warning("%s boot %d: %s", reading.node, boot, missed)

    def _retrying(self, call: Callable[[], T]) -> T:
        """Runs one store call until it works and returns what it returns,
        logging each failure and waiting retry_seconds between tries. Raises
        NotStored when the server starts to stop first."""
        while not self._stopping.is_set():
            try:
                return call()
            except StoreError as error:
                log.error("%s; trying again in %g s", error, self._retry_seconds)
            self._stopping.wait(self._retry_seconds)
        raise NotStored
