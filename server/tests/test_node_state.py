"""Tests of each node's state (docs/data-schema.md, Node state): the five
states, the first match winning, and what counts toward each."""

import pytest

from heimdall_server.nodes import Nodes
from heimdall_server.state import NodeState
from heimdall_server.store import NodePosition, Reading

NOW = 1_794_212_345_678
SECOND = 1000


def reading(seq: int = 0, ts: int = NOW, armed: bool = True, tamper: bool = False) -> Reading:
    """An accepted reading from node-01, taken at ts, armed and untouched by default."""
    return Reading(
        node="node-01",
        boot=1,
        seq=seq,
        ts=ts,
        up_ms=5000,
        p_hpa=1009.842,
        temp_c=21.63,
        tilt_deg=0.2 if armed else None,
        armed=armed,
        tamper=tamper,
        jws="header.body.signature",
    )


@pytest.fixture
def nodes() -> Nodes:
    """The server's memory of each node, empty, as at a first start."""
    return Nodes()


def test_a_fresh_armed_untouched_reading_is_ok(nodes):
    """With nothing wrong, the state is ok: REF OK."""
    nodes.accepted(reading())
    assert nodes.state("node-01", NOW) == NodeState.OK


def test_an_unarmed_node_is_unarmed(nodes):
    """A newest reading with armed false gives unarmed."""
    nodes.accepted(reading(armed=False))
    assert nodes.state("node-01", NOW) == NodeState.UNARMED


def test_a_node_whose_newest_reading_says_tamper_is_tamper(nodes):
    """A newest reading with tamper true gives tamper."""
    nodes.accepted(reading(tamper=True))
    assert nodes.state("node-01", NOW) == NodeState.TAMPER


def test_a_reading_more_than_15_s_old_is_stale(nodes):
    """Three missed readings, more than 15 s, make the node stale; exactly 15 s does not."""
    nodes.accepted(reading())
    assert nodes.state("node-01", NOW + 15 * SECOND) == NodeState.OK
    assert nodes.state("node-01", NOW + 15 * SECOND + 1) == NodeState.STALE


def test_a_node_with_no_reading_yet_is_stale(nodes):
    """A node the server has no accepted reading from, as just after a start, is stale."""
    assert nodes.state("node-01", NOW) == NodeState.STALE


def test_a_drop_in_the_last_60_s_is_rejecting(nodes):
    """Any drop on the node's topic in the last 60 s gives rejecting; after 60 s it ends."""
    nodes.accepted(reading())
    nodes.dropped("node-01", "bad_signature", NOW)
    assert nodes.state("node-01", NOW) == NodeState.REJECTING
    assert nodes.state("node-01", NOW + 60 * SECOND) == NodeState.REJECTING
    nodes.accepted(reading(seq=1, ts=NOW + 60 * SECOND + 1))
    assert nodes.state("node-01", NOW + 60 * SECOND + 1) == NodeState.OK


def test_a_duplicate_is_not_rejecting(nodes):
    """A QoS 1 resend is normal, so a duplicate drop never makes the node rejecting."""
    nodes.accepted(reading())
    nodes.dropped("node-01", "duplicate", NOW)
    assert nodes.state("node-01", NOW) == NodeState.OK


def test_a_drop_counted_against_unknown_leaves_other_nodes_alone(nodes):
    """A message for a node with no key counts against unknown, not node-01."""
    nodes.accepted(reading())
    nodes.dropped("unknown", "unknown_id", NOW)
    assert nodes.state("node-01", NOW) == NodeState.OK


def test_rejecting_wins_over_every_other_state(nodes):
    """Rejecting is checked first: a drop hides even tamper."""
    nodes.accepted(reading(tamper=True, armed=False))
    nodes.dropped("node-01", "malformed", NOW)
    assert nodes.state("node-01", NOW + 20 * SECOND) == NodeState.REJECTING


def test_tamper_wins_over_stale_and_unarmed(nodes):
    """An old reading that says tamper still shows tamper, not stale."""
    nodes.accepted(reading(tamper=True, armed=False))
    assert nodes.state("node-01", NOW + 20 * SECOND) == NodeState.TAMPER


def test_stale_wins_over_unarmed(nodes):
    """An old unarmed reading shows stale: the server no longer knows it is only unarmed."""
    nodes.accepted(reading(armed=False))
    assert nodes.state("node-01", NOW + 20 * SECOND) == NodeState.STALE


def test_the_newest_reading_decides(nodes):
    """Arming with the button shows in the next reading, and the state follows.
    A tamper is the exception: it is held until an operator clears it
    (tests/test_tamper_hold.py)."""
    nodes.accepted(reading(seq=0, armed=False))
    nodes.accepted(reading(seq=1, ts=NOW + 5 * SECOND))
    assert nodes.state("node-01", NOW + 5 * SECOND) == NodeState.OK


def test_a_drop_just_before_a_restart_still_makes_the_node_rejecting(nodes):
    """A drop read back at start keeps the node rejecting for its 60 s, as if
    the server had never stopped: a good reading 15 s after it is not ok yet."""
    restored = NodePosition(last=(1, 0), reset_ms=None, newest=reading(), last_drop_ms=NOW)
    nodes.start_from("node-01", restored)
    nodes.accepted(reading(seq=1, ts=NOW + 15 * SECOND))
    assert nodes.state("node-01", NOW + 15 * SECOND) == NodeState.REJECTING
    nodes.accepted(reading(seq=2, ts=NOW + 60 * SECOND + 1))
    assert nodes.state("node-01", NOW + 60 * SECOND + 1) == NodeState.OK


def test_the_newest_reading_before_a_restart_still_decides(nodes):
    """The newest reading read back at start still gives the state, so a node
    that said tamper before the restart still shows tamper, not stale."""
    restored = NodePosition(last=(1, 0), reset_ms=None, newest=reading(tamper=True))
    nodes.start_from("node-01", restored)
    assert nodes.state("node-01", NOW + 20 * SECOND) == NodeState.TAMPER


def test_state_names_are_the_schemas():
    """The states go into acks and InfluxDB by these exact names."""
    assert [state.value for state in NodeState] == ["rejecting", "tamper", "stale", "unarmed", "ok"]
