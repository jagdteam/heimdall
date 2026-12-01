"""Tests of a tamper clear on the running server (ADR 0006): each 5 s state
tick reads the node's newest node_tamper_clear, so a clear ends the hold
within 5 s with no restart, while a tamper reading taken at or after the
clear still holds the node, even one accepted while the clear was being read."""

import logging

import pytest

from heimdall_server.handling import NodeStates
from heimdall_server.nodes import Nodes
from heimdall_server.state import NodeState
from heimdall_server.store import StoreError
from tests.test_handling import StateRecorder
from tests.test_node_state import NOW, SECOND, reading


class FakeClears:
    """Stands in for the store's tamper clear reads: the newest clear and the
    first tamper reading's ts from a given time, as InfluxDB would give them."""

    def __init__(self) -> None:
        """Starts with no clear and no tamper reading stored."""
        self.cleared_ms: int | None = None
        self.first_tamper_ms: int | None = None
        self.fail = False
        self.on_read = lambda: None

    def latest_tamper_clear(self, node: str) -> int | None:
        """The newest clear's time, or a StoreError as a down InfluxDB gives."""
        if self.fail:
            raise StoreError(f"could not read tamper clear of {node} from InfluxDB")
        self.on_read()
        return self.cleared_ms

    def first_tamper_since(self, node: str, start_ms: int) -> int | None:
        """The ts of the first stored tamper reading at or after start_ms."""
        first = self.first_tamper_ms
        return first if first is not None and first >= start_ms else None


@pytest.fixture
def nodes() -> Nodes:
    """The server's memory of node-01, held tamper after a reading said so and
    a later one was re-armed."""
    held = Nodes()
    held.accepted(reading(seq=0, ts=NOW - 10 * SECOND, tamper=True))
    held.accepted(reading(seq=1, ts=NOW - 5 * SECOND))
    return held


def states(nodes: Nodes, clears: FakeClears) -> NodeStates:
    """The 5 s state tick for node-01, reading clears from clears."""
    return NodeStates(nodes, ("node-01",), StateRecorder(), clears=clears)


def test_a_clear_ends_the_hold_at_the_next_tick(nodes):
    """No restart: the tick after the clear is ok."""
    clears = FakeClears()
    tick = states(nodes, clears)
    assert tick.tick(NOW) == {"node-01": NodeState.TAMPER}
    clears.cleared_ms = NOW + 1
    assert tick.tick(NOW + 2) == {"node-01": NodeState.OK}


def test_a_tamper_stored_after_the_clear_still_holds(nodes):
    """A tamper reading taken after the clear, already in InfluxDB when the
    tick reads the clear, keeps the node held."""
    clears = FakeClears()
    clears.cleared_ms, clears.first_tamper_ms = NOW, NOW + 1
    nodes.accepted(reading(seq=2, ts=NOW + 1, tamper=True))
    nodes.accepted(reading(seq=3, ts=NOW + 2))
    assert states(nodes, clears).tick(NOW + 3) == {"node-01": NodeState.TAMPER}


def test_a_tamper_accepted_while_the_clear_is_read_still_holds(nodes):
    """A tamper reading taken after the clear and accepted after the tick
    read InfluxDB, so missing from that read, still holds the node: the
    server's memory of it counts too."""
    clears = FakeClears()
    clears.cleared_ms = NOW

    def reading_lands() -> None:
        """A tamper reading, then a re-armed one, accepted mid-read."""
        nodes.accepted(reading(seq=2, ts=NOW + 1, tamper=True))
        nodes.accepted(reading(seq=3, ts=NOW + 2))

    clears.on_read = reading_lands
    assert states(nodes, clears).tick(NOW + 3) == {"node-01": NodeState.TAMPER}


def test_a_clear_that_cannot_be_read_is_logged_and_the_hold_stays(nodes, caplog):
    """With InfluxDB down, the tick logs it, keeps the hold, and still stores
    the state; the next tick, 5 s later, reads the clear again."""
    clears = FakeClears()
    clears.cleared_ms, clears.fail = NOW, True
    with caplog.at_level(logging.ERROR, logger="heimdall_server.handling"):
        assert states(nodes, clears).tick(NOW + 1) == {"node-01": NodeState.TAMPER}
    assert "could not read tamper clear of node-01" in caplog.text


def test_a_clear_is_logged_once(nodes, caplog):
    """The clear is logged when the tick first sees it, not every 5 s."""
    clears = FakeClears()
    clears.cleared_ms = NOW
    tick = states(nodes, clears)
    with caplog.at_level(logging.INFO, logger="heimdall_server.handling"):
        tick.tick(NOW + 1)
        tick.tick(NOW + 2)
    assert caplog.text.count("node-01 tamper cleared at") == 1
