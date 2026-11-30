"""Tests of serve() that need no broker or InfluxDB: a server that cannot
start its subscriber still finishes the drone feed or replay it opened, so
the feed's own InfluxDB connection is closed, and the 5 s state tick is wired
to read nodes back at start and take up a tamper clear while running."""

from pathlib import Path
from types import SimpleNamespace

from heimdall_server import serving
from heimdall_server.checks import NodeKeys
from heimdall_server.laptop_messages import LaptopFeed
from heimdall_server.pipeline import ReadingPipeline
from heimdall_server.serving import serve
from tests.fake_node import FakeNode


class OpenedDrone:
    """Stands in for a live drone feed or replay: notes whether it was finished."""

    def __init__(self) -> None:
        """Starts neither started nor finished."""
        self.started = False
        self.finished = False

    def receive(self, topic: str, payload: bytes) -> None:
        """Takes a drone state; none come in these tests."""

    def start(self, on_failure) -> None:
        """Notes the start."""
        self.started = True

    def finish(self) -> None:
        """Notes the finish, as closing the feed's store; reports no error."""
        self.finished = True


class Plan:
    """Stands in for a drone plan: opens one OpenedDrone."""

    def __init__(self) -> None:
        """Makes the drone open() hands out."""
        self.drone = OpenedDrone()

    def open(self, reference) -> OpenedDrone:
        """Hands out the drone."""
        return self.drone


def test_a_ca_file_that_is_not_a_certificate_still_finishes_the_drone(tmp_path: Path):
    """MQTT_CA_FILE holding no certificate stops the server with 1, and the
    drone it opened is finished, so its store is closed."""
    not_a_cert = tmp_path / "ca.crt"
    not_a_cert.write_text("not a certificate\n")
    settings = SimpleNamespace(ca_file=not_a_cert, mqtt_password=None)
    keys = NodeKeys({"node-01": FakeNode().public_key})
    plan = Plan()
    assert serve(settings, keys, None, None, None, plan) == 1
    assert plan.drone.finished


class StatesRecorder:
    """Stands in for NodeStates: notes how serve() made it, and runs no tick."""

    made: list[tuple[tuple, dict]] = []

    def __init__(self, *args, **kwargs) -> None:
        """Notes the arguments serve() gave."""
        StatesRecorder.made.append((args, kwargs))

    def run(self, stopping) -> None:
        """Runs no tick; the recorded arguments are what the test checks."""


class QuietSubscriber:
    """Stands in for ReadingSubscriber: never connects."""

    def __init__(self, *args) -> None:
        """Takes the arguments serve() gives and ignores them."""

    def publish(self, topic: str, message: str) -> None:
        """Nothing to publish to."""

    def request_stop(self) -> None:
        """Nothing to stop."""


def test_the_state_tick_reads_restarts_and_tamper_clears_from_the_state_store(monkeypatch):
    """serve() gives the 5 s state tick pipeline.start, so a restart reads each
    node back, and clears=state_store, so clear-tamper ends a held tamper on the
    running server within 5 s (ADR 0006). Without clears the hold would end
    only at the next restart."""
    StatesRecorder.made.clear()
    monkeypatch.setattr(serving, "NodeStates", StatesRecorder)
    monkeypatch.setattr(serving, "ReadingSubscriber", QuietSubscriber)
    monkeypatch.setattr(serving, "listen", lambda settings, subscriber: 0)
    keys = NodeKeys({"node-01": FakeNode().public_key})
    store, state_store = object(), object()
    assert serve(SimpleNamespace(), keys, None, store, state_store, None) == 0
    [(args, kwargs)] = StatesRecorder.made
    nodes, node_ids, writer, start = args
    announce = kwargs.pop("announce")
    assert (tuple(node_ids), writer, kwargs) == (("node-01",), state_store, {"clears": state_store})
    # Each tick's states go to the drone laptop through the server's signed feed.
    assert announce.__func__ is LaptopFeed.node_state
    assert isinstance(start.__self__, ReadingPipeline) and start.__func__ is ReadingPipeline.start
