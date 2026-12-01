"""Tests of the held tamper (docs/data-schema.md, Node state; ADR 0006): once
a reading says tamper, the node stays tamper until an operator clears it, even
after the button re-arms or disarms the node, and the hold is read back at
start. The clear-tamper command's arguments are checked here too."""

import pytest

from heimdall_server.cli import parse_args
from heimdall_server.nodes import Nodes
from heimdall_server.state import NodeState
from heimdall_server.store import NodePosition
from tests.test_node_state import NOW, SECOND, reading


@pytest.fixture
def nodes() -> Nodes:
    """The server's memory of each node, empty, as at a first start."""
    return Nodes()


def test_a_node_re_armed_after_a_tamper_stays_tamper(nodes):
    """A short press re-arms the node and its next reading says tamper false,
    but whoever moved it must not erase the evidence: the state stays tamper."""
    nodes.accepted(reading(seq=0, tamper=True))
    nodes.accepted(reading(seq=1, ts=NOW + 5 * SECOND))
    assert nodes.state("node-01", NOW + 5 * SECOND) == NodeState.TAMPER


def test_a_node_disarmed_after_a_tamper_stays_tamper(nodes):
    """A 3 s hold disarms the node, which also sets tamper false; still tamper, not unarmed."""
    nodes.accepted(reading(seq=0, tamper=True))
    nodes.accepted(reading(seq=1, ts=NOW + 5 * SECOND, armed=False))
    assert nodes.state("node-01", NOW + 5 * SECOND) == NodeState.TAMPER


def test_a_held_tamper_keeps_the_newest_readings_age(nodes):
    """While held, age_s is still the age of the newest accepted reading."""
    nodes.accepted(reading(seq=0, tamper=True))
    nodes.accepted(reading(seq=1, ts=NOW + 5 * SECOND))
    assert nodes.state_and_age("node-01", NOW + 7 * SECOND) == (NodeState.TAMPER, 2.0)


def test_rejecting_still_wins_over_a_held_tamper(nodes):
    """The order of the checks is unchanged: a drop in the last 60 s shows first."""
    nodes.accepted(reading(seq=0, tamper=True))
    nodes.accepted(reading(seq=1, ts=NOW + 5 * SECOND))
    nodes.dropped("node-01", "bad_signature", NOW + 6 * SECOND)
    assert nodes.state("node-01", NOW + 6 * SECOND) == NodeState.REJECTING


def test_a_held_tamper_wins_over_stale(nodes):
    """A held node that goes silent stays tamper, as a silent node whose
    newest reading says tamper always did."""
    nodes.accepted(reading(seq=0, tamper=True))
    nodes.accepted(reading(seq=1, ts=NOW + 5 * SECOND))
    assert nodes.state("node-01", NOW + 60 * SECOND) == NodeState.TAMPER


def test_a_hold_read_back_at_start_is_still_held(nodes):
    """A tamper since the newest clear, read back at start, keeps the node
    tamper though its newest reading was re-armed."""
    restored = NodePosition(
        last=(1, 1), reset_ms=None, newest=reading(seq=1), tamper_since_ms=NOW - 5 * SECOND
    )
    nodes.start_from("node-01", restored)
    assert nodes.state("node-01", NOW) == NodeState.TAMPER


def test_a_hold_with_no_reading_since_a_reset_is_tamper_not_stale(nodes):
    """A node_reset does not clear a hold: with no reading since the reset,
    the node is tamper, not stale."""
    restored = NodePosition(last=None, reset_ms=NOW, tamper_since_ms=NOW - 60 * SECOND)
    nodes.start_from("node-01", restored)
    assert nodes.state("node-01", NOW) == NodeState.TAMPER


def test_a_cleared_node_is_ok_again(nodes):
    """After the operator's clear, read back at start with no tamper since,
    the re-armed node is ok."""
    restored = NodePosition(
        last=(1, 1), reset_ms=None, newest=reading(seq=1), tamper_cleared_ms=NOW
    )
    nodes.start_from("node-01", restored)
    nodes.accepted(reading(seq=2, ts=NOW + 5 * SECOND))
    assert nodes.state("node-01", NOW + 5 * SECOND) == NodeState.OK


def test_a_tamper_after_the_clear_is_held_again(nodes):
    """A new tamper after the clear starts a new hold."""
    restored = NodePosition(last=(1, 1), reset_ms=None, tamper_cleared_ms=NOW)
    nodes.start_from("node-01", restored)
    nodes.accepted(reading(seq=2, ts=NOW + 5 * SECOND, tamper=True))
    nodes.accepted(reading(seq=3, ts=NOW + 10 * SECOND))
    assert nodes.state("node-01", NOW + 10 * SECOND) == NodeState.TAMPER


def test_a_tamper_taken_before_the_clear_does_not_hold(nodes):
    """A reading the node buffered while offline and sends after the clear,
    taken before it, shows tamper while it is the newest, as always, but is
    not held: the operator cleared from that time on."""
    restored = NodePosition(last=(1, 1), reset_ms=None, tamper_cleared_ms=NOW)
    nodes.start_from("node-01", restored)
    nodes.accepted(reading(seq=2, ts=NOW - 5 * SECOND, tamper=True))
    assert nodes.state("node-01", NOW) == NodeState.TAMPER
    nodes.accepted(reading(seq=3, ts=NOW + 5 * SECOND))
    assert nodes.state("node-01", NOW + 5 * SECOND) == NodeState.OK


def test_clear_tamper_takes_a_node_and_a_reason():
    """clear-tamper NODE --reason TEXT parses as reset-node does."""
    args = parse_args(["clear-tamper", "node-01", "--reason", " checked the mount "])
    assert (args.command, args.node, args.reason) == (
        "clear-tamper",
        "node-01",
        "checked the mount",
    )


@pytest.mark.parametrize(
    "argv",
    [
        ["clear-tamper", "Node-01", "--reason", "checked"],
        ["clear-tamper", "node-01"],
        ["clear-tamper", "node-01", "--reason", "  "],
        ["clear-tamper", "node-01", "--reason", "two\nlines"],
    ],
)
def test_clear_tamper_refuses_a_bad_node_id_or_reason(argv, capsys):
    """A bad node id, or a reason missing, empty, or not one printable line,
    exits 2 before anything is written."""
    with pytest.raises(SystemExit) as stopped:
        parse_args(argv)
    assert stopped.value.code == 2
    error = capsys.readouterr().err
    assert "node id" in error or "reason" in error
