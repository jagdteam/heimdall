"""How the server answers each reading and keeps each node's state: once the
pipeline has checked and stored a reading (pipeline.py), an accepted one is
printed and acked to its node with the node's state, before the subscriber
confirms it to the broker (decision 0016 in the team brain); and every 5 s
each node's state is worked out and stored as node_state.
"""

import logging
import threading
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Protocol

from heimdall_server.acks import AckSigner
from heimdall_server.checks import Accepted
from heimdall_server.nodes import Nodes
from heimdall_server.pipeline import ReadingPipeline
from heimdall_server.state import NodeState
from heimdall_server.store import Reading, StoreError, now_ms
from heimdall_server.subscriber import NotStored

# How often each node's state is worked out, in seconds (docs/data-schema.md, Node state).
TICK_SECONDS = 5.0

log = logging.getLogger(__name__)


def describe(reading: Reading) -> str:
    """One reading as a line of text: the node, boot, seq, the time it was
    taken in UTC, and each value, with null and true or false as JSON writes them."""
    taken = datetime.fromtimestamp(reading.ts / 1000, UTC).isoformat(timespec="milliseconds")
    tilt = "null" if reading.tilt_deg is None else reading.tilt_deg
    return (
        f"{reading.node} boot {reading.boot} seq {reading.seq} at {taken} "
        f"p_hpa {reading.p_hpa} temp_c {reading.temp_c} tilt_deg {tilt} "
        f"armed {str(reading.armed).lower()} tamper {str(reading.tamper).lower()}"
    )


class AckedReadings:
    """Hands each reading to the pipeline, which checks and stores it and logs
    any drop. Once an accepted reading is stored, prints it and returns its
    signed ack, with the node's state right after it, for the subscriber to publish."""

    def __init__(self, pipeline: ReadingPipeline, nodes: Nodes, signer: AckSigner) -> None:
        """Handles readings through the pipeline, which keeps nodes up to date,
        and signs acks with the server's key."""
        self._pipeline = pipeline
        self._nodes = nodes
        self._signer = signer

    def __call__(self, topic: str, payload: bytes) -> tuple[str, str] | None:
        """Checks and stores one received reading. Returns the topic and signed
        ack to publish when it is accepted, or None when it is dropped."""
        result = self._pipeline.handle(topic, payload)
        if not isinstance(result, Accepted):
            return None
        reading = result.reading
        # The state right after this reading was accepted, as the schema's ack says.
        state = self._nodes.state(reading.node, now_ms())
        print(f"accepted {describe(reading)}, acked {state}", flush=True)
        return self._signer.ack(reading, state)


class StateWriter(Protocol):
    """Where each node's state goes every 5 s: store.Store."""

    def write_state(self, node: str, state: str, age_s: float | None) -> None:
        """Stores one node's state and the age of its newest reading."""
        ...


class NodeStates:
    """Works out every node's state every 5 s and stores it as node_state, and
    logs each node's first state and every change, not the same state every 5 s."""

    def __init__(
        self,
        nodes: Nodes,
        node_ids: Iterable[str],
        writer: StateWriter,
        start: Callable[[str], None] = lambda node: None,
    ) -> None:
        """Covers the given nodes, every node with a key, as nodes remembers
        them, and stores their states with writer. start reads one node back
        from InfluxDB (ReadingPipeline.start) before the first tick."""
        self._nodes = nodes
        self._node_ids = tuple(node_ids)
        self._writer = writer
        self._start = start
        self._shown: dict[str, NodeState] = {}

    def tick(self, at_ms: int) -> dict[str, NodeState]:
        """Works out every node's state at at_ms, stores and logs it, and returns them all."""
        states = {}
        for node in self._node_ids:
            # The state and age from one look, never from either side of a reading.
            state, age_s = self._nodes.state_and_age(node, at_ms)
            if self._shown.get(node) != state:
                log.info("%s state: %s", node, state)
                self._shown[node] = state
            self._store(node, state, age_s)
            states[node] = state
        return states

    def _store(self, node: str, state: NodeState, age_s: float | None) -> None:
        """Stores one node's state with the age of its newest reading. A failed
        write is logged and skipped, not retried: the next tick, 5 s later,
        stores a fresh state, and the readings are what must never be lost."""
        try:
            self._writer.write_state(node, str(state), age_s)
        except StoreError as error:
            log.error("%s; the next state goes in 5 s", error)

    def run(self, stopping: threading.Event) -> None:
        """Reads every node back from InfluxDB, so the first state after a
        restart is the one from before it, not stale, then ticks now and every
        5 s until stopping is set. A server stopping while InfluxDB is down at
        start ends it before the first tick."""
        try:
            for node in self._node_ids:
                self._start(node)
        except NotStored:
            return
        self.tick(now_ms())
        while not stopping.wait(TICK_SECONDS):
            self.tick(now_ms())
