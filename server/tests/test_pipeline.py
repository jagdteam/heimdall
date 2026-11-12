"""Tests for the reading pipeline (decision 0016 in the team brain): each
message is checked once, then what the check decided is stored, and only a
stored message is let go. A store that fails is logged and retried, and a
server that stops meanwhile leaves the message for the broker to send again.

The checks themselves are HMDL-28's. Until they land, these tests use a stand-in
that reads "boot,seq" from the payload and applies only the schema's order
rules (5 and 6), so the pipeline's part can be shown on its own."""

import logging
import threading

import pytest

from heimdall_server.pipeline import ReadingPipeline, Reject
from heimdall_server.store import NodePosition, StoreError
from heimdall_server.subscriber import NotStored
from tests.influxdb_setup import query, reading, stored_points

TOPIC = "heimdall/v1/node/node-01/reading"


class FakeStore:
    """A store in memory for the pipeline's own tests: it keeps what it is
    given, knows the positions it is told, and fails the given number of calls
    first, as an InfluxDB that is down and comes back."""

    def __init__(self, positions: dict | None = None, failures: int = 0) -> None:
        """Starts empty, with the given positions and failures to come."""
        self.readings: list = []
        self.rejects: list = []
        self.positions = positions or {}
        self.position_reads: list[str] = []
        self.failures = failures

    def _fail_if_down(self, what: str) -> None:
        """Raises StoreError, as the real store does, while failures are left."""
        if self.failures > 0:
            self.failures -= 1
            raise StoreError(f"could not write {what} to InfluxDB at http://localhost:9: down")

    def write_reading(self, reading) -> None:
        """Keeps the reading, unless InfluxDB is down."""
        self._fail_if_down(f"node_reading {reading.node}")
        self.readings.append(reading)

    def write_reject(self, node: str, reason: str) -> None:
        """Keeps the reject, unless InfluxDB is down."""
        self._fail_if_down(f"node_reject {node} {reason}")
        self.rejects.append((node, reason))

    def position(self, node: str) -> NodePosition:
        """Returns the node's position as told, unless InfluxDB is down."""
        self._fail_if_down(f"the position of {node}")
        self.position_reads.append(node)
        return self.positions.get(node, NodePosition(last=None, reset_ms=None))


class OrderCheck:
    """Stands in for HMDL-28's checks: reads "boot,seq" from the payload and
    applies the schema's order rules against the position it is handed, and
    records every call."""

    def __init__(self) -> None:
        """Starts with no calls."""
        self.calls: list[tuple] = []

    def __call__(self, topic: str, payload: bytes, position: NodePosition, now_ms: int):
        """Returns a Reading, or a duplicate or replay Reject."""
        self.calls.append((topic, payload, position))
        node = topic.split("/")[3]
        boot, seq = (int(part) for part in payload.split(b","))
        if position.last == (boot, seq):
            return Reject(node, "duplicate")
        if position.last is not None and (boot, seq) < position.last:
            return Reject(node, "replay")
        return reading(node, boot=boot, seq=seq)


def pipeline(store, check=None, retry_seconds: float = 0.01) -> ReadingPipeline:
    """A pipeline on the given store, with the order check unless told otherwise."""
    return ReadingPipeline(store, check or OrderCheck(), threading.Event(), retry_seconds)


def test_an_accepted_reading_is_stored_and_becomes_the_last_accepted():
    """A reading the check accepts is stored, and the next message is checked
    against it."""
    store, check = FakeStore(), OrderCheck()
    flow = pipeline(store, check)
    flow.handle(TOPIC, b"3,10")
    flow.handle(TOPIC, b"3,11")
    assert [(r.boot, r.seq) for r in store.readings] == [(3, 10), (3, 11)]
    assert check.calls[1][2].last == (3, 10)


def test_a_dropped_message_is_stored_as_a_reject():
    """A message the check drops becomes a node_reject with its node and
    reason, and nothing else."""
    store = FakeStore()
    flow = pipeline(store, lambda topic, payload, position, now: Reject("unknown", "unknown_id"))
    flow.handle("heimdall/v1/node/node-99/reading", b"junk")
    assert store.rejects == [("unknown", "unknown_id")]
    assert store.readings == []


def test_the_first_message_from_a_node_reads_where_it_left_off():
    """The first message from a node is checked against its position read back
    from InfluxDB, which is read once, not for every message."""
    store = FakeStore(positions={"node-01": NodePosition(last=(4, 7), reset_ms=1_000)})
    check = OrderCheck()
    flow = pipeline(store, check)
    flow.handle(TOPIC, b"4,7")
    flow.handle(TOPIC, b"4,8")
    assert check.calls[0][2] == NodePosition(last=(4, 7), reset_ms=1_000)
    assert store.rejects == [("node-01", "duplicate")]
    assert store.position_reads == ["node-01"]


def test_a_topic_id_outside_the_schema_is_never_looked_up():
    """A topic id the schema does not allow is checked with no position, and
    never sent to InfluxDB as a query."""
    store, check = FakeStore(), OrderCheck()
    pipeline(store, check).handle("heimdall/v1/node/Bad Id/reading", b"1,0")
    assert store.position_reads == []
    assert check.calls[0][2] == NodePosition(last=None, reset_ms=None)


def test_a_failed_store_is_logged_and_retried_until_it_works(caplog):
    """While InfluxDB is down, each failed write is logged with what and where,
    and tried again until it lands. The check runs once, so a retry can never
    turn the reading into its own duplicate."""
    store, check = FakeStore(failures=3), OrderCheck()
    with caplog.at_level(logging.ERROR, logger="heimdall_server.pipeline"):
        pipeline(store, check).handle(TOPIC, b"3,10")
    errors = [record.getMessage() for record in caplog.records]
    assert len(errors) == 3
    assert all("http://localhost:9" in error and "trying again" in error for error in errors)
    assert [(r.boot, r.seq) for r in store.readings] == [(3, 10)]
    assert len(check.calls) == 1


def test_stopping_while_influxdb_is_down_leaves_the_reading_for_the_broker():
    """A server told to stop while it cannot store a reading gives up at once
    with NotStored, so the subscriber leaves it unacknowledged and the broker
    sends it again after the restart."""
    store = FakeStore(failures=10**9)
    stopping = threading.Event()
    flow = ReadingPipeline(store, OrderCheck(), stopping, retry_seconds=30)
    threading.Timer(0.2, stopping.set).start()
    with pytest.raises(NotStored):
        flow.handle(TOPIC, b"3,10")
    assert store.readings == []


def test_a_gap_in_seq_within_a_boot_is_logged(caplog):
    """Readings the node skipped (decision 0017) show as a gap in seq, which is
    logged with the node, the boot, the missing range, and how many."""
    flow = pipeline(FakeStore())
    with caplog.at_level(logging.WARNING, logger="heimdall_server.pipeline"):
        flow.handle(TOPIC, b"3,10")
        flow.handle(TOPIC, b"3,14")
    messages = [record.getMessage() for record in caplog.records]
    assert messages == ["node-01 boot 3: seq 11 to 13 missed (3 readings)"]


def test_one_skipped_reading_is_logged_and_none_is_not(caplog):
    """A single skipped reading is a gap too, while readings in a row log nothing."""
    flow = pipeline(FakeStore())
    with caplog.at_level(logging.WARNING, logger="heimdall_server.pipeline"):
        flow.handle(TOPIC, b"3,10")
        flow.handle(TOPIC, b"3,11")
        flow.handle(TOPIC, b"3,13")
    messages = [record.getMessage() for record in caplog.records]
    assert messages == ["node-01 boot 3: seq 12 missed (1 reading)"]


def test_a_new_boot_is_logged_and_is_not_a_gap(caplog):
    """A higher boot is a reboot, logged as one, not a gap in seq."""
    flow = pipeline(FakeStore())
    with caplog.at_level(logging.INFO, logger="heimdall_server.pipeline"):
        flow.handle(TOPIC, b"3,10")
        flow.handle(TOPIC, b"4,0")
    messages = [record.getMessage() for record in caplog.records]
    assert messages == ["node-01 started boot 4 (was boot 3, last seq 10)"]


def test_a_restarted_server_does_not_accept_a_replay(store, influxdb, node_id):
    """After a restart, the pipeline reads the last accepted (boot, seq) back
    from InfluxDB, so a resent reading is dropped as a duplicate, an older one
    as a replay, and only a newer one is stored."""
    topic = f"heimdall/v1/node/{node_id}/reading"
    first = pipeline(store)
    first.handle(topic, b"2,5")
    first.handle(topic, b"2,6")
    restarted = pipeline(store)
    for payload in (b"2,6", b"2,4", b"2,7"):
        restarted.handle(topic, payload)
    stored = sorted(point["seq"] for point in stored_points(influxdb, "node_reading", node_id))
    assert stored == [5, 6, 7]
    rejects = sorted(record.values["reason"] for record in query(influxdb, "node_reject", node_id))
    assert rejects == ["duplicate", "replay"]
