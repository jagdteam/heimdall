"""Tests of the 5 s state tick (docs/data-schema.md, Node state): it runs
every 5 s, has each node read back from InfluxDB before its first state, so a
restart does not show stale, and stores a state and an age from one moment."""

from heimdall_server.handling import TICK_SECONDS, NodeStates
from heimdall_server.nodes import Nodes
from heimdall_server.state import NodeState
from heimdall_server.store import NodePosition, Reading
from heimdall_server.subscriber import NotStored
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


def test_each_node_is_read_back_before_the_first_tick():
    """Before its first tick, the tick has every node read back from InfluxDB,
    so the first state after a restart is the one from before it, not stale."""
    nodes = Nodes()
    started = []

    def start(node: str) -> None:
        """Restores a tamper reading, as InfluxDB would."""
        started.append(node)
        old = reading(node, boot=1, seq=0, tamper=True)
        nodes.start_from(node, NodePosition(last=(1, 0), reset_ms=None, newest=old))

    recorder = StateRecorder()
    NodeStates(nodes, ("node-01", "node-02"), recorder, start).run(StopAfter(1))
    assert started == ["node-01", "node-02"]
    [(_, first_state, first_age), (_, second_state, _)] = recorder.states
    assert (first_state, second_state) == ("tamper", "tamper")
    assert first_age is not None and first_age >= 60


def test_a_server_stopping_before_its_nodes_are_read_back_ends_the_tick():
    """With InfluxDB down at start, stopping the server ends the tick quietly,
    with no state stored from an empty memory."""

    def start(node: str) -> None:
        """Gives up, as the pipeline does once the server stops."""
        raise NotStored

    recorder = StateRecorder()
    NodeStates(Nodes(), ("node-01",), recorder, start).run(StopAfter(1))
    assert recorder.states == []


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


class Announcements:
    """Stands in for the server's publisher to the drone laptop: keeps every
    node state handed to it as (node, at_ms, state, age_s)."""

    def __init__(self) -> None:
        """Starts with nothing announced."""
        self.sent: list[tuple[str, int, str, float | None]] = []

    def __call__(self, node: str, at_ms: int, state: NodeState, age_s: float | None) -> None:
        """Keeps one announced node state."""
        self.sent.append((node, at_ms, state, age_s))


def test_each_tick_announces_every_nodes_state_with_the_time_it_was_worked_out():
    """Each tick hands every node's state to the laptop's publisher, stamped
    with the tick's time, with the same state and age it stores."""
    nodes = Nodes()
    nodes.accepted(reading("node-01", boot=1, seq=0, ts=10_000))
    announced = Announcements()
    recorder = StateRecorder()
    NodeStates(nodes, ("node-01", "node-02"), recorder, announce=announced).tick(12_500)
    assert announced.sent == [
        ("node-01", 12_500, NodeState.OK, 2.5),
        ("node-02", 12_500, NodeState.STALE, None),
    ]
    assert recorder.states == [("node-01", "ok", 2.5), ("node-02", "stale", None)]


def test_a_state_influxdb_could_not_take_is_still_announced():
    """With InfluxDB down, the laptop still hears the node's state: it is
    what keeps a tamper from hiding behind an old ok."""
    nodes = Nodes()
    nodes.accepted(reading("node-01", boot=1, seq=0, ts=10_000, tamper=True))
    announced = Announcements()
    NodeStates(nodes, ("node-01",), StateRecorder(fail=True), announce=announced).tick(11_000)
    assert announced.sent == [("node-01", 11_000, NodeState.TAMPER, 1.0)]
