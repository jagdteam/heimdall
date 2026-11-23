"""The server's memory of each node: where it left off, its latest operator
reset, its newest accepted reading, its held tamper, and its dropped
messages, by reason.

Only the caller changes it, and only once a reading or a drop is stored
(decision 0016 in the team brain), so a reading the store could not take is
not counted as the last accepted when the broker sends it again. The reading
worker changes it while the 5 s state tick reads it, so a lock guards both.
"""

import threading
from collections import Counter
from dataclasses import dataclass, field

from heimdall_server.altitude import NodeReference
from heimdall_server.state import NodeState, state_of
from heimdall_server.store import NodePosition, Reading

# The one drop that never makes a node rejecting: a resend is normal after QoS 1.
DUPLICATE = "duplicate"


@dataclass
class NodeRecord:
    """One node: its last accepted (boot, seq), or None before the first; its
    latest reset in UTC milliseconds, or None if never reset; its newest
    accepted reading since that reset; when it last had a drop that counts
    toward rejecting, by the server clock; when an operator last cleared its
    tamper, by the server clock, or None if never; the ts of its first reading
    that said tamper since then, which holds it tamper (ADR 0006), or None;
    and its drops by reason since the server started."""

    last: tuple[int, int] | None = None
    reset_ms: int | None = None
    newest: Reading | None = None
    last_drop_ms: int | None = None
    tamper_cleared_ms: int | None = None
    tamper_since_ms: int | None = None
    drops: Counter[str] = field(default_factory=Counter)


class Nodes:
    """Every node the server has heard of, by id, starting empty."""

    def __init__(self) -> None:
        """Starts with no nodes; a node gets a record the first time it is used."""
        self._records: dict[str, NodeRecord] = {}
        # Reentrant, since the methods below call record() while holding it.
        self._lock = threading.RLock()

    def record(self, node: str) -> NodeRecord:
        """The node's record, made empty the first time it is asked for."""
        with self._lock:
            return self._records.setdefault(node, NodeRecord())

    def start_from(self, node: str, position: NodePosition) -> None:
        """Sets where the node left off, as read back from InfluxDB at start
        (Store.position), so a restart does not reopen replays, and its newest
        reading, counted drop, and held tamper, so its state goes on as before
        the restart."""
        with self._lock:
            record = self.record(node)
            record.last = position.last
            record.reset_ms = position.reset_ms
            record.newest = position.newest
            record.last_drop_ms = position.last_drop_ms
            record.tamper_cleared_ms = position.tamper_cleared_ms
            record.tamper_since_ms = position.tamper_since_ms

    def accepted(self, reading: Reading) -> None:
        """Records a stored reading as the node's last accepted and newest. A
        reading that says tamper, taken at or after the operator's last clear,
        holds the node tamper from its ts on, as Store.position reads it back."""
        with self._lock:
            record = self.record(reading.node)
            record.last = (reading.boot, reading.seq)
            record.newest = reading
            cleared_ms = record.tamper_cleared_ms
            if reading.tamper and (cleared_ms is None or reading.ts >= cleared_ms):
                since_ms = record.tamper_since_ms
                record.tamper_since_ms = (
                    reading.ts if since_ms is None else min(since_ms, reading.ts)
                )

    def dropped(self, node: str, reason: str, at_ms: int) -> int:
        """Counts one message dropped at at_ms (the server clock) for the node,
        and returns how many it has had for that reason since the server started."""
        with self._lock:
            record = self.record(node)
            if reason != DUPLICATE:
                record.last_drop_ms = at_ms
            record.drops[reason] += 1
            return record.drops[reason]

    def reference(self, node: str, at_ms: int) -> NodeReference | None:
        """The node's newest accepted pressure and whether its state is ok at
        at_ms, for the drone altitude's correction, or None with no reading yet."""
        with self._lock:
            newest = self.record(node).newest
            if newest is None:
                return None
            return NodeReference(p_hpa=newest.p_hpa, ok=self.state(node, at_ms) == NodeState.OK)

    def state(self, node: str, now_ms: int) -> NodeState:
        """The node's state at now_ms (docs/data-schema.md, Node state)."""
        return self.state_and_age(node, now_ms)[0]

    def state_and_age(self, node: str, now_ms: int) -> tuple[NodeState, float | None]:
        """The node's state at now_ms and its newest accepted reading's age
        then, in seconds, or None with no reading yet. Both come from one look
        under the lock, so a reading landing meanwhile cannot pair one
        reading's state with another's age."""
        with self._lock:
            record = self.record(node)
            newest, last_drop_ms = record.newest, record.last_drop_ms
            held = record.tamper_since_ms is not None
        age_s = None if newest is None else (now_ms - newest.ts) / 1000
        state = state_of(
            last_drop_ms=last_drop_ms,
            newest_ts=newest.ts if newest else None,
            armed=newest.armed if newest else False,
            tamper=held or (newest is not None and newest.tamper),
            now_ms=now_ms,
        )
        return state, age_s
