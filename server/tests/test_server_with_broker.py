"""Tests of the whole step 3 server half: the server, run as a person runs it,
logs in to the real broker over TLS and prints what the fake node publishes.
They need Docker; conftest.py starts and removes the broker."""

import os
import secrets
import subprocess

import pytest

from tests.conftest import INFRA_DIR, Broker, ServerProcess
from tests.fake_node import FakeNode

READING_TOPIC = "heimdall/v1/node/node-01/reading"


@pytest.fixture
def server_env(broker: Broker, tmp_path):
    """A .env for a server that logs in to the test broker correctly."""
    return broker.write_server_env(tmp_path / "server.env")


def publish(broker: Broker, node: FakeNode, message: str) -> None:
    """Publishes a message from the fake node to the test broker as node-01."""
    node.publish(broker.host, broker.port, broker.ca_file, broker.passwords["node-01"], message)


def make_another_ca(folder):
    """Makes a second, unrelated CA with infra/make-certs.sh and returns its certificate's path."""
    subprocess.run(
        ["bash", str(INFRA_DIR / "make-certs.sh")],
        env={**os.environ, "BROKER_CERTS_DIR": str(folder)},
        check=True,
        capture_output=True,
    )
    return folder / "ca.crt"


def test_server_prints_a_fake_node_reading(broker, server_env):
    server = ServerProcess(server_env)
    try:
        server.wait_for("subscribed to heimdall/v1/node/+/reading")
        node = FakeNode()
        reading = node.next_reading()
        publish(broker, node, reading)
        assert server.wait_for(reading) == f"{READING_TOPIC} {reading}"
    finally:
        assert server.stop() == 0


def test_readings_sent_while_the_server_is_stopped_are_printed_after_restart(broker, server_env):
    # The first run makes the broker keep a session for the server.
    first = ServerProcess(server_env)
    first.wait_for("subscribed to heimdall/v1/node/+/reading")
    assert first.stop() == 0

    node = FakeNode()
    missed = [node.next_reading(), node.next_reading()]
    for reading in missed:
        publish(broker, node, reading)

    second = ServerProcess(server_env)
    try:
        for reading in missed:
            assert second.wait_for(reading) == f"{READING_TOPIC} {reading}"
    finally:
        assert second.stop() == 0


def test_server_stops_with_an_error_when_the_broker_refuses_its_login(broker, tmp_path):
    wrong = secrets.token_hex(8)  # random, so it is never the broker's password
    env = broker.write_server_env(tmp_path / "server.env", MQTT_PASSWORD=wrong)
    server = ServerProcess(env)
    assert server.wait_for_exit() == 1
    server.wait_for("broker refused the login")


def test_server_stops_with_an_error_when_it_cannot_verify_the_broker(broker, tmp_path):
    # A CA that did not sign the broker's certificate, as when infra/certs on
    # this machine and on the broker's machine differ, or someone poses as the broker.
    other_ca = make_another_ca(tmp_path / "other-certs")
    env = broker.write_server_env(tmp_path / "server.env", MQTT_CA_FILE=str(other_ca))
    server = ServerProcess(env)
    assert server.wait_for_exit() == 1
    server.wait_for("cannot verify the broker's certificate")
