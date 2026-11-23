"""Tests of each node's state across a server restart, against the test
InfluxDB: the newest counted drop and the newest reading are read back at
start, so the state goes on as if the server had never stopped. They need
Docker; conftest.py starts and removes InfluxDB."""

import threading

from heimdall_server.handling import NodeStates
from heimdall_server.state import NodeState
from heimdall_server.store import now_ms
from tests.check_helpers import body, signed
from tests.fake_node import FakeNode
from tests.test_handling import StateRecorder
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


def test_the_first_state_after_a_restart_is_the_one_from_before(store, node_id):
    """Before the node sends anything after a restart, the first state stored
    is already tamper, with the newest reading's age, not stale with none."""
    node = FakeNode(node_id=node_id)
    first = Bench(store, node)
    first.handle(signed(node, body(node, tamper=True)))
    restarted = Bench(store, node)
    recorder = StateRecorder()
    stopping = threading.Event()
    stopping.set()
    NodeStates(restarted.nodes, (node_id,), recorder, restarted.pipeline.start).run(stopping)
    [(_, state, age_s)] = recorder.states
    assert state == "tamper"
    assert age_s is not None and 0 <= age_s < 10
