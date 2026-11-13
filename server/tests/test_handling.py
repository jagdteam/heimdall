"""Tests of how the server answers each reading and keeps each node's state:
once the pipeline has stored an accepted reading, it is acked with the node's
state; a dropped one gets no ack; and every 5 s each node's state is worked out."""

import json
import logging
import threading
import time

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from heimdall_server import jws
from heimdall_server.acks import AckSigner
from heimdall_server.altitude import NodeReference
from heimdall_server.checks import NodeKeys, ReadingChecker
from heimdall_server.handling import AckedReadings, NodeStates
from heimdall_server.nodes import Nodes
from heimdall_server.pipeline import ReadingPipeline
from heimdall_server.state import NodeState
from heimdall_server.store import NodePosition, Reading, StoreError
from tests.check_helpers import body, signed
from tests.fake_node import FakeNode

TOPIC = "heimdall/v1/node/node-01/reading"


class MemoryStore:
    """Stands in for InfluxDB: no node has been heard from before, and every
    write is kept in the order it came, so a test can see what was stored when."""

    def __init__(self) -> None:
        """Starts with nothing stored."""
        self.writes: list[str] = []

    def position(self, node: str) -> NodePosition:
        """No node has left off anywhere yet."""
        return NodePosition(last=None, reset_ms=None)

    def write_reading(self, reading: Reading) -> None:
        """Keeps an accepted reading's seq."""
        self.writes.append(f"reading {reading.seq}")

    def write_reject(self, node: str, reason: str) -> None:
        """Keeps a dropped message's reason."""
        self.writes.append(f"reject {reason}")


@pytest.fixture
def server_key() -> ec.EllipticCurvePrivateKey:
    """A throwaway server key for signing acks."""
    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
def node() -> FakeNode:
    """A fake node-01 with a fresh key."""
    return FakeNode()


@pytest.fixture
def nodes() -> Nodes:
    """The server's memory of each node, shared by the pipeline and the state tick."""
    return Nodes()


@pytest.fixture
def store() -> MemoryStore:
    """A store that keeps every write."""
    return MemoryStore()


@pytest.fixture
def handler(node, nodes, store, server_key) -> AckedReadings:
    """Handles readings from the fake node through the real pipeline and checks."""
    checker = ReadingChecker(NodeKeys({"node-01": node.public_key}), nodes)
    pipeline = ReadingPipeline(store, checker, nodes, threading.Event())
    return AckedReadings(pipeline, nodes, AckSigner(server_key))


def ack_body(ack: tuple[str, str]) -> dict:
    """The body of a signed ack."""
    return json.loads(jws.split(ack[1].encode()).body)


def test_an_accepted_reading_is_stored_then_acked(handler, node, store, server_key):
    """A reading that passes is stored, then acked on its node's topic with
    the node's state right after it, ok here, signed with the server's key."""
    ack = handler(TOPIC, node.next_reading().encode())
    assert store.writes == ["reading 0"]
    assert ack is not None
    topic, signed_ack = ack
    assert topic == "heimdall/v1/node/node-01/ack"
    assert jws.verifies(server_key.public_key(), jws.split(signed_ack.encode()))
    assert ack_body(ack)["state"] == "ok"


def test_a_dropped_message_is_stored_and_gets_no_ack(handler, store, caplog):
    """A dropped message is stored as a reject, logged with its reason and
    count, and gets no ack."""
    with caplog.at_level(logging.WARNING):
        assert handler(TOPIC, b"not.a.jws") is None
        assert handler(TOPIC, b"not.a.jws") is None
    assert store.writes == ["reject malformed", "reject malformed"]
    assert "2 malformed from it so far" in caplog.text


def test_the_ack_state_includes_a_recent_drop(handler, node):
    """After a drop, the next accepted reading is acked as rejecting."""
    handler(TOPIC, b"not.a.jws")
    assert ack_body(handler(TOPIC, node.next_reading().encode()))["state"] == "rejecting"


def test_a_reading_over_15_s_old_is_acked_as_stale(handler, node):
    """A reading the node buffered through an outage is accepted, but acked
    as stale, since it is no longer a reference for now."""
    old = signed(node, body(node, ts=int(time.time() * 1000) - 20_000))
    assert ack_body(handler(TOPIC, old))["state"] == "stale"


def test_a_duplicate_does_not_make_the_ack_rejecting(handler, node):
    """A resend of the last accepted reading is normal after QoS 1, so the
    next reading is still acked as ok."""
    message = node.next_reading().encode()
    handler(TOPIC, message)
    assert handler(TOPIC, message) is None
    assert ack_body(handler(TOPIC, node.next_reading().encode()))["state"] == "ok"


def test_each_tick_logs_only_the_states_that_changed(handler, node, nodes, caplog):
    """Every 5 s each node's state is worked out; the log shows a node's
    first state and each change, not the same state every 5 s."""
    states = NodeStates(nodes, ("node-01",), StateRecorder())
    message = node.next_reading()
    now = json.loads(jws.split(message.encode()).body)["ts"]
    with caplog.at_level(logging.INFO, logger="heimdall_server.handling"):
        assert states.tick(now) == {"node-01": NodeState.STALE}
        assert states.tick(now + 5000) == {"node-01": NodeState.STALE}
        handler(TOPIC, message.encode())
        states.tick(now + 5000)
    lines = [record.getMessage() for record in caplog.records]
    assert lines == ["node-01 state: stale", "node-01 state: ok"]


def test_a_tick_covers_every_node_with_a_key(nodes):
    """A node that has never sent anything still gets a state every 5 s: stale."""
    assert NodeStates(nodes, ("node-01",), StateRecorder()).tick(0) == {"node-01": NodeState.STALE}


def test_the_tick_runs_until_the_server_stops(nodes):
    """The tick runs on its own thread from the start, and ends once the server stops."""
    stopping = threading.Event()
    thread = threading.Thread(
        target=NodeStates(nodes, ("node-01",), StateRecorder()).run, args=(stopping,)
    )
    thread.start()
    stopping.set()
    thread.join(timeout=2)
    assert not thread.is_alive()


class StateRecorder:
    """Stands in for the store's node_state writes, keeping each as (node, state, age_s)."""

    def __init__(self, fail: bool = False) -> None:
        """Starts with nothing written; fail makes every write raise as a down InfluxDB does."""
        self.states: list[tuple[str, str, float | None]] = []
        self.fail = fail

    def write_state(self, node: str, state: str, age_s: float | None) -> None:
        """Keeps one node_state write, or fails as the store does."""
        if self.fail:
            raise StoreError(f"could not write node_state {node} to InfluxDB at http://localhost:9")
        self.states.append((node, state, age_s))


def test_each_tick_stores_every_nodes_state_and_reading_age(handler, node, nodes):
    """Every 5 s each node's state is stored as node_state, with the age of
    its newest accepted reading in seconds, or no age before its first."""
    recorder = StateRecorder()
    states = NodeStates(nodes, ("node-01",), recorder)
    message = node.next_reading()
    ts = json.loads(jws.split(message.encode()).body)["ts"]
    states.tick(ts)
    handler(TOPIC, message.encode())
    states.tick(ts + 2500)
    assert recorder.states == [("node-01", "stale", None), ("node-01", "ok", 2.5)]


def test_a_tick_that_cannot_store_logs_it_and_keeps_going(nodes, caplog):
    """With InfluxDB down, the state write is logged and skipped: the next
    tick, 5 s later, writes a fresh state, so there is nothing to retry."""
    states = NodeStates(nodes, ("node-01",), StateRecorder(fail=True))
    with caplog.at_level(logging.ERROR, logger="heimdall_server.handling"):
        assert states.tick(0) == {"node-01": NodeState.STALE}
    assert "could not write node_state node-01" in caplog.text


def test_the_node_reference_is_the_newest_pressure_and_whether_the_node_is_ok(handler, node, nodes):
    """The altitude correction gets the node's newest accepted pressure, and
    ok only while the node's state is ok: never a pressure from a stale node."""
    assert nodes.reference("node-01", 0) is None
    message = node.next_reading()
    now = json.loads(jws.split(message.encode()).body)["ts"]
    handler(TOPIC, message.encode())
    assert nodes.reference("node-01", now) == NodeReference(p_hpa=1009.842, ok=True)
    assert nodes.reference("node-01", now + 15_001) == NodeReference(p_hpa=1009.842, ok=False)
