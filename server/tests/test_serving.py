"""Tests of serve() that need no broker or InfluxDB: a server that cannot
start its subscriber still finishes the drone feed or replay it opened, so
the feed's own InfluxDB connection is closed."""

from pathlib import Path
from types import SimpleNamespace

from heimdall_server.checks import NodeKeys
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
