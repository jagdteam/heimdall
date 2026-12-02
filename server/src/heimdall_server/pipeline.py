"""The server's path for each received reading (server/README.md, How
readings are stored): check it once, store what the check decided in InfluxDB, and only then
let the subscriber confirm it to the broker. While InfluxDB is down, the
reading waits here, tried again every few seconds with each failure logged,
and the broker holds everything behind it.

The checks are checks.py's (docs/data-schema.md, Server checks). They only
decide, against what Nodes remembers of each node; the pipeline fills Nodes in
from InfluxDB on a node's first message and records each outcome in it only
once that outcome is stored, as nodes.py asks.
"""

import logging
import threading
from collections.abc import Callable
from typing import Protocol, TypeVar

from heimdall_server.checks import Accepted, Reason, Rejected
from heimdall_server.nodes import Nodes
from heimdall_server.store import NODE_ID, NodePosition, Reading, StoreError, now_ms
from heimdall_server.subscriber import NotStored

# How long to wait before trying InfluxDB again, in seconds.
RETRY_SECONDS = 5.0

log = logging.getLogger(__name__)

T = TypeVar("T")


class Checker(Protocol):
    """What the pipeline needs from checks.ReadingChecker. A check never
    raises: a message it cannot read is Rejected as bad_body, since an error
    stops the server and leaves the message first in line for the next start."""

    def check(self, topic: str, payload: bytes, now_ms: int) -> Accepted | Rejected:
        """The reading to store, or why the message is dropped."""
        ...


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
    """Checks each message, stores the result, and keeps Nodes up to date.
    handle() is called by one thread at a time, the subscriber's worker;
    start() also by the 5 s state tick."""

    def __init__(
        self,
        store: ReadingStore,
        checker: Checker,
        nodes: Nodes,
        stopping: threading.Event,
        retry_seconds: float = RETRY_SECONDS,
    ) -> None:
        """Prepares the pipeline. nodes is the memory checker reads, and
        stopping is set when the server starts to stop, which ends any wait
        for InfluxDB at once."""
        self._store = store
        self._checker = checker
        self._nodes = nodes
        self._stopping = stopping
        self._retry_seconds = retry_seconds
        self._started: set[str] = set()
        # The reading worker and the 5 s state tick both start nodes, so one at
        # a time: a node is read back once, and before any of its readings is checked.
        self._starting = threading.Lock()

    def handle(self, topic: str, payload: bytes) -> Accepted | Rejected:
        """Checks one message and returns what the check decided once it is
        stored, so the subscriber may confirm it. Raises NotStored when the
        server stops first."""
        self.start(topic_node(topic))
        at_ms = now_ms()
        result = self._checker.check(topic, payload, at_ms)
        if isinstance(result, Rejected):
            reason = str(result.reason)
            self._retrying(lambda: self._store.write_reject(result.node, reason))
            count = self._nodes.dropped(result.node, reason, at_ms)
            # A duplicate is normal after the broker sends a reading again.
            level = logging.INFO if result.reason == Reason.DUPLICATE else logging.WARNING
            log.log(
                level,
                "dropped a message from %s: %s (%s; %d %s from it so far)",
                result.node,
                reason,
                result.detail,
                count,
                reason,
            )
            return result
        reading = result.reading
        before = self._nodes.record(reading.node).last
        self._retrying(lambda: self._store.write_reading(reading))
        self._nodes.accepted(reading)
        self._log_order(reading, before)
        return result

    def start(self, node: str) -> None:
        """Fills in where the node left off from InfluxDB, at the first state
        tick or the node's first message, whichever comes first, so a restart
        neither reopens replays nor forgets the node's state. An id the schema
        does not allow is never sent to InfluxDB; the checks drop it. Raises
        NotStored when the server stops while InfluxDB is down."""
        with self._starting:
            if node in self._started or not NODE_ID.fullmatch(node):
                return
            position = self._retrying(lambda: self._store.position(node))
            self._nodes.start_from(node, position)
            self._started.add(node)

    def _log_order(self, reading: Reading, before: tuple[int, int] | None) -> None:
        """Logs a new boot, or a gap in seq within one boot: readings the node
        skipped (node/README.md), or that the server dropped."""
        if before is None:
            return
        boot, seq = before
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
