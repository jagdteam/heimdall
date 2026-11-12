"""Tests of how the server handles each reading until the store is wired in:
an accepted reading is recorded and acked with the node's state, a dropped
one is counted and gets no ack, and every 5 s each node's state is worked out."""

import json
import logging

import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from heimdall_server import jws
from heimdall_server.acks import AckSigner
from heimdall_server.altitude import NodeReference
from heimdall_server.checks import NodeKeys, ReadingChecker
from heimdall_server.handling import CheckedReadings
from heimdall_server.nodes import Nodes
from heimdall_server.state import NodeState
from tests.fake_node import FakeNode

TOPIC = "heimdall/v1/node/node-01/reading"


@pytest.fixture
def server_key() -> ec.EllipticCurvePrivateKey:
    """A throwaway server key for signing acks."""
    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
def node() -> FakeNode:
    """A fake node-01 with a fresh key."""
    return FakeNode()


@pytest.fixture
def handler(node: FakeNode, server_key) -> CheckedReadings:
    """Handles readings from the fake node, signing acks with the server key."""
    nodes = Nodes()
    checker = ReadingChecker(NodeKeys({"node-01": node.public_key}), nodes)
    return CheckedReadings(checker, nodes, AckSigner(server_key), ("node-01",))


def ts_of(message: str) -> int:
    """The ts in a signed reading's body."""
    return json.loads(jws.split(message.encode()).body)["ts"]


def test_an_accepted_reading_returns_its_signed_ack(handler, node, server_key):
    """A reading that passes is acked with the node's state right after it, ok here."""
    message = node.next_reading()
    ack = handler.handle(TOPIC, message.encode(), ts_of(message))
    assert ack is not None
    topic, signed_ack = ack
    assert topic == "heimdall/v1/node/node-01/ack"
    parts = jws.split(signed_ack.encode())
    assert jws.verifies(server_key.public_key(), parts)
    assert json.loads(parts.body)["state"] == "ok"


def test_a_dropped_message_returns_no_ack_and_is_counted(handler, node, caplog):
    """A dropped message is logged with its reason and count, and gets no ack."""
    with caplog.at_level(logging.WARNING):
        assert handler.handle(TOPIC, b"not.a.jws", 0) is None
        assert handler.handle(TOPIC, b"not.a.jws", 0) is None
    assert "malformed" in caplog.text
    assert "2 malformed from it so far" in caplog.text


def test_the_ack_state_includes_a_recent_drop(handler, node):
    """After a drop, the next accepted reading is acked as rejecting."""
    message = node.next_reading()
    now = ts_of(message)
    handler.handle(TOPIC, b"not.a.jws", now)
    topic, signed_ack = handler.handle(TOPIC, message.encode(), now)
    assert json.loads(jws.split(signed_ack.encode()).body)["state"] == "rejecting"


def test_each_tick_logs_only_the_states_that_changed(handler, node, caplog):
    """Every 5 s each node's state is worked out; the log shows a node's
    first state and each change, not the same state every 5 s."""
    message = node.next_reading()
    now = ts_of(message)
    with caplog.at_level(logging.INFO):
        assert handler.tick(now) == {"node-01": NodeState.STALE}
        assert handler.tick(now + 5000) == {"node-01": NodeState.STALE}
        handler.handle(TOPIC, message.encode(), now)
        handler.tick(now + 5000)
    lines = [record.getMessage() for record in caplog.records if "state" in record.getMessage()]
    assert lines == ["node-01 state: stale", "node-01 state: ok"]


def test_a_tick_covers_every_node_with_a_key(handler):
    """A node that has never sent anything still gets a state every 5 s: stale."""
    assert handler.tick(0) == {"node-01": NodeState.STALE}


def test_the_node_reference_is_the_newest_pressure_and_whether_the_node_is_ok(handler, node):
    """The altitude correction gets the node's newest accepted pressure, and
    ok only while the node's state is ok: never a pressure from a stale node."""
    assert handler.reference("node-01", 0) is None
    message = node.next_reading()
    now = ts_of(message)
    handler.handle(TOPIC, message.encode(), now)
    assert handler.reference("node-01", now) == NodeReference(p_hpa=1009.842, ok=True)
    assert handler.reference("node-01", now + 15_001) == NodeReference(p_hpa=1009.842, ok=False)
