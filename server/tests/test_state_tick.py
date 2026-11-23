"""Tests of the 5 s state tick (docs/data-schema.md, Node state): it runs
every 5 s, and stores a state and an age from one moment."""

from heimdall_server.handling import TICK_SECONDS, NodeStates
from heimdall_server.nodes import Nodes
from heimdall_server.store import Reading
from tests.influxdb_setup import reading
from tests.test_handling import StateRecorder


class StopAfter:
    """Stands in for the server's stopping event: keeps how long each wait was
    asked to last, and says the server is stopping on the given wait."""

    def __init__(self, waits: int) -> None:
        """Stops on the waits-th wait."""
        self.waits: list[float] = []
        self._stop_on = waits

    def wait(self, timeout: float) -> bool:
        """Keeps the timeout and returns at once, True once stopping."""
        self.waits.append(timeout)
        return len(self.waits) >= self._stop_on


def test_the_state_is_worked_out_now_and_then_every_5_s():
    """The tick stores every node's state at once, then once after each 5 s wait."""
    recorder = StateRecorder()
    stopping = StopAfter(3)
    NodeStates(Nodes(), ("node-01",), recorder).run(stopping)
    assert TICK_SECONDS == 5.0
    assert stopping.waits == [5.0, 5.0, 5.0]
    assert len(recorder.states) == 3


class ReadingLandsBetweenLocks:
    """Stands in for the lock of the server's memory of each node. The first
    time it is let go, a reading is accepted, as if the reading worker took
    the lock right then."""

    def __init__(self, nodes: Nodes, landing: Reading) -> None:
        """Wraps the nodes' own lock, with the reading that lands."""
        self._nodes = nodes
        self._lock = nodes._lock
        self._landing: Reading | None = landing
        self._depth = 0

    def __enter__(self) -> None:
        """Takes the real lock."""
        self._lock.acquire()
        self._depth += 1

    def __exit__(self, *exc_info: object) -> None:
        """Lets the real lock go, and the first time it is free, lands the reading."""
        self._depth -= 1
        self._lock.release()
        if self._depth == 0 and self._landing is not None:
            landing, self._landing = self._landing, None
            self._nodes.accepted(landing)


def test_a_tick_stores_a_state_and_age_from_the_same_moment():
    """A reading landing while the tick works never pairs the old state with
    the new reading's age: a node stale for 20 s is stored with age 20, not 0."""
    nodes = Nodes()
    nodes.accepted(reading("node-01", boot=1, seq=0, ts=0))
    nodes._lock = ReadingLandsBetweenLocks(nodes, reading("node-01", boot=1, seq=1, ts=20_000))
    recorder = StateRecorder()
    NodeStates(nodes, ("node-01",), recorder).tick(20_000)
    assert recorder.states == [("node-01", "stale", 20.0)]
