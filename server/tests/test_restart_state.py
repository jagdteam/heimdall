"""Tests of each node's state across a server restart, against the test
InfluxDB: the newest counted drop and the newest reading are read back at
start, so the state goes on as if the server had never stopped. They need
Docker; conftest.py starts and removes InfluxDB."""

from heimdall_server.state import NodeState
from heimdall_server.store import now_ms
from tests.fake_node import FakeNode
from tests.test_pipeline import Bench


def test_a_drop_just_before_a_restart_keeps_the_node_rejecting(store, node_id):
    """A message dropped just before a restart still makes the next good
    reading's state rejecting, as the schema keeps it for 60 s."""
    node = FakeNode(node_id=node_id)
    first = Bench(store, node)
    first.handle(first.reading(1, 0))
    first.handle(b"not.a.jws")
    restarted = Bench(store, node)
    restarted.handle(restarted.reading(1, 1))
    assert restarted.nodes.state(node_id, now_ms()) == NodeState.REJECTING


def test_a_duplicate_just_before_a_restart_does_not(store, node_id):
    """A QoS 1 resend before a restart is normal, so the state after it is ok."""
    node = FakeNode(node_id=node_id)
    first = Bench(store, node)
    resent = first.reading(1, 0)
    first.handle(resent)
    first.handle(resent)
    restarted = Bench(store, node)
    restarted.handle(restarted.reading(1, 1))
    assert restarted.nodes.state(node_id, now_ms()) == NodeState.OK
