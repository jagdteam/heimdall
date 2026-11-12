"""How the server handles each reading until the store is wired into the
reading flow: check it, record it, and ack it with the node's state; and
every 5 s, work out each node's state.

Nothing is stored yet, so an outcome is recorded in Nodes as soon as it is
known. Once the store is wired in, it comes first: store, then record and
ack, then confirm to the broker (decision 0016 in the team brain).
"""

import logging
import threading
from collections.abc import Iterable
from datetime import UTC, datetime

from heimdall_server.acks import AckSigner
from heimdall_server.altitude import NodeReference
from heimdall_server.checks import Accepted, ReadingChecker
from heimdall_server.nodes import Nodes
from heimdall_server.state import NodeState
from heimdall_server.store import Reading, now_ms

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


class CheckedReadings:
    """Checks each reading, prints an accepted one and returns its signed ack,
    and logs a dropped one with its reason and how many of those its node has
    had. Readings arrive on the MQTT thread and ticks on the main one, so a
    lock keeps them from changing Nodes at the same time."""

    def __init__(
        self,
        checker: ReadingChecker,
        nodes: Nodes,
        signer: AckSigner,
        node_ids: Iterable[str],
    ) -> None:
        """Handles readings with the given checks, memory of each node, and
        ack signer; ticks cover the given nodes, every node with a key."""
        self._checker = checker
        self._nodes = nodes
        self._signer = signer
        self._node_ids = tuple(node_ids)
        self._shown: dict[str, NodeState] = {}
        self._lock = threading.Lock()

    def __call__(self, topic: str, payload: bytes) -> tuple[str, str] | None:
        """Handles one received reading at the time now; see handle()."""
        return self.handle(topic, payload, now_ms())

    def handle(self, topic: str, payload: bytes, at_ms: int) -> tuple[str, str] | None:
        """Checks one reading received at at_ms (UTC ms). Returns the topic and
        signed ack to publish when it is accepted, or None when it is dropped."""
        with self._lock:
            result = self._checker.check(topic, payload, at_ms)
            if not isinstance(result, Accepted):
                count = self._nodes.dropped(result.node, result.reason, at_ms)
                log.warning(
                    "dropped a message from %s: %s (%s; %d %s from it so far)",
                    result.node,
                    result.reason,
                    result.detail,
                    count,
                    result.reason,
                )
                return None
            reading = result.reading
            self._nodes.accepted(reading)
            # The state right after this reading was accepted, as the schema's ack says.
            state = self._nodes.state(reading.node, at_ms)
        print(f"accepted {describe(reading)}, acked {state}", flush=True)
        return self._signer.ack(reading, state)

    def reference(self, node: str, at_ms: int) -> NodeReference | None:
        """The node's newest accepted pressure and whether its state is ok at
        at_ms, for the drone altitude's correction, or None with no reading yet."""
        with self._lock:
            newest = self._nodes.record(node).newest
            if newest is None:
                return None
            ok = self._nodes.state(node, at_ms) == NodeState.OK
        return NodeReference(p_hpa=newest.p_hpa, ok=ok)

    def tick(self, at_ms: int) -> dict[str, NodeState]:
        """Works out every node's state at at_ms, as the server does every 5 s,
        logs each node's first state and every change, and returns them all."""
        with self._lock:
            states = {node: self._nodes.state(node, at_ms) for node in self._node_ids}
        for node, state in states.items():
            if self._shown.get(node) != state:
                log.info("%s state: %s", node, state)
                self._shown[node] = state
        return states
