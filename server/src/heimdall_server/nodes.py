"""The server's memory of each node: where it left off, its latest operator
reset, and how many of its messages were dropped, by reason.

Only the caller changes it, and only once a reading or a drop is stored
(decision 0016 in the team brain), so a reading the store could not take is
not counted as the last accepted when the broker sends it again.
"""

from collections import Counter
from dataclasses import dataclass, field

from heimdall_server.store import NodePosition, Reading


@dataclass
class NodeRecord:
    """One node: its last accepted (boot, seq), or None before the first; its
    latest reset in UTC milliseconds, or None if never reset; and its drops by reason."""

    last: tuple[int, int] | None = None
    reset_ms: int | None = None
    drops: Counter[str] = field(default_factory=Counter)


class Nodes:
    """Every node the server has heard of, by id, starting empty."""

    def __init__(self) -> None:
        """Starts with no nodes; a node gets a record the first time it is used."""
        self._records: dict[str, NodeRecord] = {}

    def record(self, node: str) -> NodeRecord:
        """The node's record, made empty the first time it is asked for."""
        return self._records.setdefault(node, NodeRecord())

    def start_from(self, node: str, position: NodePosition) -> None:
        """Sets where the node left off, as read back from InfluxDB at start
        (Store.position), so a restart does not reopen replays."""
        record = self.record(node)
        record.last = position.last
        record.reset_ms = position.reset_ms

    def accepted(self, reading: Reading) -> None:
        """Records a stored reading's (boot, seq) as the node's last accepted."""
        self.record(reading.node).last = (reading.boot, reading.seq)

    def dropped(self, node: str, reason: str) -> int:
        """Counts one dropped message for the node and returns how many it has
        had for that reason since the server started."""
        drops = self.record(node).drops
        drops[reason] += 1
        return drops[reason]
