"""Tests of the whole step 3 server half: the server, run as a person runs it,
logs in to the real broker over TLS and prints what the fake node publishes.
They need Docker; conftest.py starts and removes the broker."""

import secrets

import pytest

from tests.conftest import Broker, ServerProcess, make_certs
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
    return make_certs(folder) / "ca.crt"


def test_server_prints_a_fake_node_reading(broker, server_env):
    """A reading the fake node publishes prints as one line, topic then message."""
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
    """The broker keeps readings for a stopped server and it prints them once it is back."""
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
    """A wrong password stops the server with an error instead of retrying forever."""
    wrong = secrets.token_hex(8)  # random, so it is never the broker's password
    env = broker.write_server_env(tmp_path / "server.env", MQTT_PASSWORD=wrong)
    server = ServerProcess(env)
    assert server.wait_for_exit() == 1
    server.wait_for("broker refused the login")


def test_server_stops_with_an_error_when_it_cannot_verify_the_broker(broker, tmp_path):
    """A broker certificate the CA did not sign stops the server at start."""
    # A CA that did not sign the broker's certificate, as when infra/certs on
    # this machine and on the broker's machine differ, or someone poses as the broker.
    other_ca = make_another_ca(tmp_path / "other-certs")
    env = broker.write_server_env(tmp_path / "server.env", MQTT_CA_FILE=str(other_ca))
    server = ServerProcess(env)
    assert server.wait_for_exit() == 1
    server.wait_for("cannot verify the broker's certificate")


def test_server_logs_each_failed_reconnect_and_carries_on(own_broker, tmp_path):
    """While the broker is down, each failed reconnect is logged, and once it
    is back the server reconnects and prints readings again."""
    server = ServerProcess(own_broker.write_server_env(tmp_path / "server.env"))
    try:
        server.wait_for("subscribed to heimdall/v1/node/+/reading")
        own_broker.compose("stop", "mosquitto")
        server.wait_for("lost the broker")
        server.wait_for("reconnecting to the broker failed", timeout=15)
        back = len(server.lines)
        own_broker.compose("start", "mosquitto")
        server.wait_for("subscribed to heimdall/v1/node/+/reading", timeout=30, since=back)
        node = FakeNode()
        reading = node.next_reading()
        publish(own_broker, node, reading)
        assert server.wait_for(reading) == f"{READING_TOPIC} {reading}"
    finally:
        assert server.stop() == 0


def test_server_stops_when_the_brokers_certificate_changes_to_another_ca(own_broker, tmp_path):
    """A broker that comes back mid-run with a certificate from another CA
    stops the server with an error, rather than it retrying silently forever."""
    server = ServerProcess(own_broker.write_server_env(tmp_path / "server.env"))
    try:
        server.wait_for("subscribed to heimdall/v1/node/+/reading")
        other_certs = make_certs(tmp_path / "other")
        own_broker.compose("up", "-d", "--force-recreate", "mosquitto", certs=other_certs)
        assert server.wait_for_exit(timeout=30) == 1
        server.wait_for("cannot verify the broker's certificate")
    finally:
        server.stop()


def test_a_second_server_with_the_same_login_stops_the_first(broker, server_env):
    """Two copies of the server would knock each other off the broker forever
    and split the readings between them, so the one pushed off stops and says why."""
    first = ServerProcess(server_env)
    first.wait_for("subscribed to heimdall/v1/node/+/reading")
    second = ServerProcess(server_env)
    try:
        second.wait_for("subscribed to heimdall/v1/node/+/reading")
        assert first.wait_for_exit() == 1
        first.wait_for("another server logged in")
        node = FakeNode()
        reading = node.next_reading()
        publish(broker, node, reading)
        assert second.wait_for(reading) == f"{READING_TOPIC} {reading}"
    finally:
        first.stop()
        assert second.stop() == 0


def test_a_reading_the_server_cannot_print_stops_it_with_that_error(broker, server_env):
    """When printing a reading fails, as with python -m heimdall_server | head -1,
    the error says so, rather than blaming the broker."""
    server = ServerProcess(server_env, output_closed=True)
    try:
        server.wait_for("subscribed to heimdall/v1/node/+/reading")
        node = FakeNode()
        publish(broker, node, node.next_reading())
        assert server.wait_for_exit() == 1
        server.wait_for("could not handle a reading")
        assert not any("cannot reach the broker" in line for line in server.lines)
    finally:
        server.stop()


def test_ca_file_that_is_not_a_certificate_is_a_clear_error(broker, tmp_path):
    """An MQTT_CA_FILE that exists but holds no certificate stops the server
    with an error naming the file, not a traceback."""
    not_a_certificate = tmp_path / "ca.crt"
    not_a_certificate.write_text("not a certificate\n")
    env = broker.write_server_env(tmp_path / "server.env", MQTT_CA_FILE=str(not_a_certificate))
    server = ServerProcess(env)
    assert server.wait_for_exit() == 1
    server.wait_for("is not a CA certificate")
    assert not any("Traceback" in line for line in server.lines)
