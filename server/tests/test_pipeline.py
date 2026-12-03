"""Tests for the reading pipeline (server/README.md, How readings are stored), with the
server's real checks on readings the fake node signs: each message is checked
once, then what the check decided is stored, and only then remembered as the
node's last accepted. A store that fails is logged and retried, and a server
that stops meanwhile leaves the message for the broker to send again."""

import logging
import threading

import pytest

from heimdall_server.checks import NodeKeys, ReadingChecker
from heimdall_server.nodes import Nodes
from heimdall_server.pipeline import ReadingPipeline
from heimdall_server.store import NodePosition, StoreError
from heimdall_server.subscriber import NotStored
from tests.fake_node import FakeNode
from tests.influxdb_setup import query, stored_points


class FakeStore:
    """A store in memory for the pipeline's own tests: it keeps what it is
    given and knows the positions it is told. It fails the given number of
    calls of any kind first, then the given number of writes, as an InfluxDB
    that is down and comes back."""

    def __init__(
        self, positions: dict | None = None, failures: int = 0, write_failures: int = 0
    ) -> None:
        """Starts empty, with the given positions and failures to come."""
        self.readings: list = []
        self.rejects: list = []
        self.positions = positions or {}
        self.position_reads: list[str] = []
        self.failures = failures
        self.write_failures = write_failures

    def _fail_if_down(self, what: str, write: bool) -> None:
        """Raises StoreError, as the real store does, while failures are left."""
        if self.failures > 0 or (write and self.write_failures > 0):
            if self.failures > 0:
                self.failures -= 1
            else:
                self.write_failures -= 1
            raise StoreError(f"could not write {what} to InfluxDB at http://localhost:9: down")

    def write_reading(self, reading) -> None:
        """Keeps the reading, unless InfluxDB is down."""
        self._fail_if_down(f"node_reading {reading.node}", write=True)
        self.readings.append(reading)

    def write_reject(self, node: str, reason: str) -> None:
        """Keeps the reject, unless InfluxDB is down."""
        self._fail_if_down(f"node_reject {node} {reason}", write=True)
        self.rejects.append((node, reason))

    def position(self, node: str) -> NodePosition:
        """Returns the node's position as told, unless InfluxDB is down."""
        self._fail_if_down(f"the position of {node}", write=False)
        self.position_reads.append(node)
        return self.positions.get(node, NodePosition(last=None, reset_ms=None))


class CountingChecker:
    """The server's real checks against one fake node's key, counting each call."""

    def __init__(self, node: FakeNode, nodes: Nodes) -> None:
        """Checks against the node's public key and the given memory of each node."""
        self._checker = ReadingChecker(NodeKeys({node.node_id: node.public_key}), nodes)
        self.calls = 0

    def check(self, topic: str, payload: bytes, now_ms: int):
        """Runs the real checks and counts the call."""
        self.calls += 1
        return self._checker.check(topic, payload, now_ms)


class Bench:
    """A pipeline with the real checks for one fake node, on the given store,
    as one run of the server."""

    def __init__(
        self,
        store,
        node: FakeNode | None = None,
        stopping: threading.Event | None = None,
        retry_seconds: float = 0.01,
    ) -> None:
        """Starts the run with an empty memory of each node, as a server start does."""
        self.store = store
        self.node = node or FakeNode()
        self.nodes = Nodes()
        self.checker = CountingChecker(self.node, self.nodes)
        self.topic = f"heimdall/v1/node/{self.node.node_id}/reading"
        self.pipeline = ReadingPipeline(
            store, self.checker, self.nodes, stopping or threading.Event(), retry_seconds
        )

    def reading(self, boot: int, seq: int) -> bytes:
        """The node's reading at the given boot and seq, signed, as MQTT payload bytes."""
        self.node.boot, self.node.seq = boot, seq
        return self.node.next_reading().encode()

    def handle(self, payload: bytes, topic: str | None = None):
        """Hands one message to the pipeline on the node's topic, or the given one."""
        return self.pipeline.handle(topic or self.topic, payload)

    def last(self) -> tuple[int, int] | None:
        """The node's last accepted (boot, seq), as the checks see it."""
        return self.nodes.record(self.node.node_id).last


def test_an_accepted_reading_is_stored_and_becomes_the_last_accepted():
    """A reading the checks accept is stored, and the next one is checked against it."""
    bench = Bench(FakeStore())
    bench.handle(bench.reading(3, 10))
    bench.handle(bench.reading(3, 11))
    assert [(r.boot, r.seq) for r in bench.store.readings] == [(3, 10), (3, 11)]
    assert bench.last() == (3, 11)


def test_a_dropped_message_is_stored_and_logged_with_its_reason(caplog):
    """A message the checks drop becomes a node_reject with its node and
    reason, and is logged with the checks' detail and how many such drops the
    node has had."""
    bench = Bench(FakeStore())
    with caplog.at_level(logging.WARNING, logger="heimdall_server.pipeline"):
        bench.handle(b"not.a.jws")
        bench.handle(b"not.a.jws")
    assert bench.store.rejects == [("node-01", "malformed"), ("node-01", "malformed")]
    assert bench.store.readings == []
    [first, second] = [record.getMessage() for record in caplog.records]
    assert first.startswith("dropped a message from node-01: malformed (")
    assert first.endswith("; 1 malformed from it so far)")
    assert second.endswith("; 2 malformed from it so far)")


def test_the_first_message_from_a_node_is_checked_against_where_it_left_off():
    """A node's last accepted reading is read back from InfluxDB on its first
    message, once, so a resend after a restart is a duplicate."""
    bench = Bench(FakeStore(positions={"node-01": NodePosition(last=(4, 7), reset_ms=None)}))
    bench.handle(bench.reading(4, 7))
    bench.handle(bench.reading(4, 8))
    assert bench.store.rejects == [("node-01", "duplicate")]
    assert [(r.boot, r.seq) for r in bench.store.readings] == [(4, 8)]
    assert bench.store.position_reads == ["node-01"]


def test_a_topic_id_outside_the_schema_is_never_looked_up():
    """A topic id the schema does not allow is dropped as unknown_id, counted
    against unknown, and never sent to InfluxDB as a query."""
    bench = Bench(FakeStore())
    bench.handle(bench.reading(1, 0), topic="heimdall/v1/node/Bad Id/reading")
    assert bench.store.rejects == [("unknown", "unknown_id")]
    assert bench.store.position_reads == []


def test_a_failed_store_is_logged_and_retried_until_it_works(caplog):
    """While InfluxDB is down, each failed write is logged with what and where,
    and tried again until it lands. The checks run once, so a retry can never
    turn the reading into its own duplicate."""
    bench = Bench(FakeStore(write_failures=3))
    with caplog.at_level(logging.ERROR, logger="heimdall_server.pipeline"):
        bench.handle(bench.reading(3, 10))
    errors = [record.getMessage() for record in caplog.records]
    assert len(errors) == 3
    assert all("http://localhost:9" in error and "trying again" in error for error in errors)
    assert [(r.boot, r.seq) for r in bench.store.readings] == [(3, 10)]
    assert bench.checker.calls == 1


def test_a_node_whose_position_cannot_be_read_is_not_checked_yet():
    """With InfluxDB down at a node's first message, the pipeline waits for its
    position rather than check it against nothing, which would accept a replay."""
    bench = Bench(FakeStore(failures=2, positions={"node-01": NodePosition((4, 7), None)}))
    bench.handle(bench.reading(4, 7))
    assert bench.store.rejects == [("node-01", "duplicate")]
    assert bench.store.readings == []


def test_stopping_while_influxdb_is_down_leaves_the_reading_unremembered():
    """A server told to stop while it cannot store a reading gives up at once
    with NotStored, and does not remember the reading as accepted, so the
    broker's copy after the restart is checked as new, not as a duplicate."""
    stopping = threading.Event()
    bench = Bench(FakeStore(write_failures=10**9), stopping=stopping, retry_seconds=30)
    threading.Timer(0.2, stopping.set).start()
    with pytest.raises(NotStored):
        bench.handle(bench.reading(3, 10))
    assert bench.store.readings == []
    assert bench.last() is None


def test_a_gap_in_seq_within_a_boot_is_logged(caplog):
    """Readings the node skipped (node/README.md) show as a gap in seq, which is
    logged with the node, the boot, the missing range, and how many."""
    bench = Bench(FakeStore())
    with caplog.at_level(logging.WARNING, logger="heimdall_server.pipeline"):
        bench.handle(bench.reading(3, 10))
        bench.handle(bench.reading(3, 14))
    messages = [record.getMessage() for record in caplog.records]
    assert messages == ["node-01 boot 3: seq 11 to 13 missed (3 readings)"]


def test_one_skipped_reading_is_logged_and_none_is_not(caplog):
    """A single skipped reading is a gap too, while readings in a row log nothing."""
    bench = Bench(FakeStore())
    with caplog.at_level(logging.WARNING, logger="heimdall_server.pipeline"):
        bench.handle(bench.reading(3, 10))
        bench.handle(bench.reading(3, 11))
        bench.handle(bench.reading(3, 13))
    messages = [record.getMessage() for record in caplog.records]
    assert messages == ["node-01 boot 3: seq 12 missed (1 reading)"]


def test_a_new_boot_is_logged_and_is_not_a_gap(caplog):
    """A higher boot is a reboot, logged as one, not a gap in seq."""
    bench = Bench(FakeStore())
    with caplog.at_level(logging.INFO, logger="heimdall_server.pipeline"):
        bench.handle(bench.reading(3, 10))
        bench.handle(bench.reading(4, 0))
    messages = [record.getMessage() for record in caplog.records]
    assert messages == ["node-01 started boot 4 (was boot 3, last seq 10)"]


def test_a_restarted_server_does_not_accept_a_replay(store, influxdb, node_id):
    """After a restart, the pipeline reads the last accepted (boot, seq) back
    from InfluxDB, so the same signed reading sent again is dropped as a
    duplicate, an older one as a replay, and only a newer one is stored."""
    node = FakeNode(node_id=node_id)
    first = Bench(store, node)
    first.handle(first.reading(2, 5))
    last = first.reading(2, 6)
    first.handle(last)
    older = first.reading(2, 4)
    restarted = Bench(store, node)
    restarted.handle(last)
    restarted.handle(older)
    restarted.handle(restarted.reading(2, 7))
    stored = sorted(point["seq"] for point in stored_points(influxdb, "node_reading", node_id))
    assert stored == [5, 6, 7]
    rejects = sorted(record.values["reason"] for record in query(influxdb, "node_reject", node_id))
    assert rejects == ["duplicate", "replay"]
