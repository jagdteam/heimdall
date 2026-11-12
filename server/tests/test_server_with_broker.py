"""Tests of the whole server half so far: the server, run as a person runs
it, logs in to the real broker over TLS, checks what the fake node publishes,
stores the outcome in the test InfluxDB, and prints each accepted reading or
logs why it dropped one. They need Docker; conftest.py and influxdb_setup.py
start and remove the broker and InfluxDB."""

import base64
import json
import secrets

import pytest

from tests.conftest import Broker, ServerProcess, make_certs
from tests.fake_node import FakeNode, base64url
from tests.influxdb_setup import stored_points

SUBSCRIBED = "subscribed to heimdall/v1/node/+/reading"


@pytest.fixture
def node() -> FakeNode:
    """The fake node-01, whose public key the server is given."""
    return FakeNode()


@pytest.fixture
def influx_env(influxdb, store) -> dict[str, str]:
    """The test InfluxDB's settings for the server. node-01 is reset first, as
    after a flash erase, so the readings other tests stored for it never count
    as its last accepted."""
    store.write_reset("node-01", "a new test")
    return influxdb.env()


@pytest.fixture
def server_env(broker: Broker, node: FakeNode, influx_env, tmp_path):
    """A .env for a server that logs in to the test broker correctly, knows
    the fake node, and stores in the test InfluxDB."""
    return broker.write_server_env(tmp_path / "server.env", node, **influx_env)


def publish(broker: Broker, node: FakeNode, message: str) -> None:
    """Publishes a message from the fake node to the test broker as node-01."""
    node.publish(broker.host, broker.port, broker.ca_file, broker.passwords["node-01"], message)


def fields_of(message: str) -> dict:
    """The body of a compact JWS message, read as JSON."""
    part = message.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def accepted(message: str) -> str:
    """The start of the line the server prints when it accepts this reading."""
    fields = fields_of(message)
    return f"accepted {fields['node']} boot {fields['boot']} seq {fields['seq']} at "


def make_another_ca(folder):
    """Makes a second, unrelated CA with infra/make-certs.sh and returns its certificate's path."""
    return make_certs(folder) / "ca.crt"


def test_server_accepts_a_fake_node_reading(broker, node, server_env):
    """A reading the fake node signs and publishes passes every check and
    prints as one line with its values."""
    server = ServerProcess(server_env)
    try:
        server.wait_for(SUBSCRIBED)
        server.wait_for("checking readings from node-01")
        reading = node.next_reading()
        publish(broker, node, reading)
        line = server.wait_for(accepted(reading))
        assert line.endswith("p_hpa 1009.842 temp_c 21.63 tilt_deg 0.2 armed true tamper false")
    finally:
        assert server.stop() == 0


def test_an_accepted_reading_is_stored_in_influxdb(broker, node, server_env, influxdb):
    """An accepted reading is in InfluxDB, with its whole signed message, by
    the time the server prints it, so the dashboard and the 72 h run see what
    the server saw."""
    server = ServerProcess(server_env)
    try:
        server.wait_for(SUBSCRIBED)
        reading = node.next_reading()
        publish(broker, node, reading)
        server.wait_for(accepted(reading))
        points = stored_points(influxdb, "node_reading", "node-01")
        [point] = [point for point in points if point["jws"] == reading]
        fields = fields_of(reading)
        assert (point["boot"], point["seq"]) == (fields["boot"], fields["seq"])
    finally:
        assert server.stop() == 0


def test_a_restarted_server_drops_a_replayed_reading(broker, node, server_env):
    """A server started again reads where the node left off back from
    InfluxDB, so the same signed reading sent again is a duplicate and an
    older one a replay, while a newer one is still accepted."""
    older, newest = node.next_reading(), node.next_reading()
    first = ServerProcess(server_env)
    try:
        first.wait_for(SUBSCRIBED)
        publish(broker, node, older)
        first.wait_for(accepted(older))
        publish(broker, node, newest)
        first.wait_for(accepted(newest))
    finally:
        assert first.stop() == 0
    second = ServerProcess(server_env)
    try:
        second.wait_for(SUBSCRIBED)
        publish(broker, node, newest)
        second.wait_for("dropped a message from node-01: duplicate")
        publish(broker, node, older)
        second.wait_for("dropped a message from node-01: replay")
        later = node.next_reading()
        publish(broker, node, later)
        second.wait_for(accepted(later))
    finally:
        assert second.stop() == 0


def test_changed_readings_drop_with_the_right_reason(broker, node, server_env):
    """With the fake node on the real broker, a reading signed by another key,
    a broken message, a signed body for another node, and a resend each drop
    with the reason the schema gives, and good readings around them still pass."""
    server = ServerProcess(server_env)
    try:
        server.wait_for(SUBSCRIBED)
        impostor = FakeNode()
        publish(broker, node, impostor.next_reading())
        server.wait_for("dropped a message from node-01: bad_signature")

        publish(broker, node, "not.a.jws")
        server.wait_for("dropped a message from node-01: malformed")

        fields = fields_of(node.next_reading())
        fields["node"] = "node-02"
        publish(broker, node, node.sign(json.dumps(fields, separators=(",", ":")).encode()))
        server.wait_for("dropped a message from node-01: bad_body")

        reading = node.next_reading()
        publish(broker, node, reading)
        server.wait_for(accepted(reading))
        publish(broker, node, reading)
        server.wait_for("dropped a message from node-01: duplicate")

        swapped = reading.split(".")
        swapped[1] = base64url(json.dumps({**fields_of(reading), "p_hpa": 900.0}).encode())
        before = len(server.lines)
        publish(broker, node, ".".join(swapped))
        server.wait_for("dropped a message from node-01: bad_signature", since=before)

        later = node.next_reading()
        publish(broker, node, later)
        server.wait_for(accepted(later))
        assert not any("Traceback" in line for line in server.lines)
    finally:
        assert server.stop() == 0


def test_readings_sent_while_the_server_is_stopped_are_accepted_after_restart(
    broker, node, server_env
):
    """The broker keeps readings for a stopped server and it checks and
    accepts them once it is back."""
    # The first run makes the broker keep a session for the server.
    first = ServerProcess(server_env)
    first.wait_for(SUBSCRIBED)
    assert first.stop() == 0

    missed = [node.next_reading(), node.next_reading()]
    for reading in missed:
        publish(broker, node, reading)

    second = ServerProcess(server_env)
    try:
        for reading in missed:
            second.wait_for(accepted(reading))
    finally:
        assert second.stop() == 0


def test_server_stops_with_an_error_when_the_broker_refuses_its_login(
    broker, node, influx_env, tmp_path
):
    """A wrong password stops the server with an error instead of retrying forever."""
    wrong = secrets.token_hex(8)  # random, so it is never the broker's password
    env = broker.write_server_env(tmp_path / "server.env", node, **influx_env, MQTT_PASSWORD=wrong)
    server = ServerProcess(env)
    assert server.wait_for_exit() == 1
    server.wait_for("broker refused the login")


def test_server_stops_with_an_error_when_it_cannot_verify_the_broker(
    broker, node, influx_env, tmp_path
):
    """A broker certificate the CA did not sign stops the server at start."""
    # A CA that did not sign the broker's certificate, as when infra/certs on
    # this machine and on the broker's machine differ, or someone poses as the broker.
    other_ca = make_another_ca(tmp_path / "other-certs")
    env = broker.write_server_env(
        tmp_path / "server.env", node, **influx_env, MQTT_CA_FILE=str(other_ca)
    )
    server = ServerProcess(env)
    assert server.wait_for_exit() == 1
    server.wait_for("cannot verify the broker's certificate")


def test_server_stops_with_an_error_when_the_node_key_is_missing(
    broker, node, influx_env, tmp_path
):
    """With no node public key, the server refuses to start rather than
    dropping every reading as unknown_id."""
    missing = str(tmp_path / "keys" / "node-01.pub")
    env = broker.write_server_env(
        tmp_path / "server.env", node, **influx_env, NODE_PUBLIC_KEY_PATH=missing
    )
    server = ServerProcess(env)
    assert server.wait_for_exit() == 1
    server.wait_for("NODE_PUBLIC_KEY_PATH: no node public key")


def test_server_logs_each_failed_reconnect_and_carries_on(own_broker, node, influx_env, tmp_path):
    """While the broker is down, each failed reconnect is logged, and once it
    is back the server reconnects and accepts readings again."""
    server = ServerProcess(own_broker.write_server_env(tmp_path / "server.env", node, **influx_env))
    try:
        server.wait_for(SUBSCRIBED)
        own_broker.compose("stop", "mosquitto")
        server.wait_for("lost the broker")
        server.wait_for("reconnecting to the broker failed", timeout=15)
        back = len(server.lines)
        own_broker.compose("start", "mosquitto")
        server.wait_for(SUBSCRIBED, timeout=30, since=back)
        reading = node.next_reading()
        publish(own_broker, node, reading)
        server.wait_for(accepted(reading))
    finally:
        assert server.stop() == 0


def test_server_stops_when_the_brokers_certificate_changes_to_another_ca(
    own_broker, node, influx_env, tmp_path
):
    """A broker that comes back mid-run with a certificate from another CA
    stops the server with an error, rather than it retrying silently forever."""
    server = ServerProcess(own_broker.write_server_env(tmp_path / "server.env", node, **influx_env))
    try:
        server.wait_for(SUBSCRIBED)
        other_certs = make_certs(tmp_path / "other")
        own_broker.compose("up", "-d", "--force-recreate", "mosquitto", certs=other_certs)
        assert server.wait_for_exit(timeout=30) == 1
        server.wait_for("cannot verify the broker's certificate")
    finally:
        server.stop()


def test_a_second_server_with_the_same_login_stops_the_first(broker, node, server_env):
    """Two copies of the server would knock each other off the broker forever
    and split the readings between them, so the one pushed off stops and says why."""
    first = ServerProcess(server_env)
    first.wait_for(SUBSCRIBED)
    second = ServerProcess(server_env)
    try:
        second.wait_for(SUBSCRIBED)
        assert first.wait_for_exit() == 1
        first.wait_for("another server logged in")
        reading = node.next_reading()
        publish(broker, node, reading)
        second.wait_for(accepted(reading))
    finally:
        first.stop()
        assert second.stop() == 0


def test_a_reading_the_server_cannot_print_stops_it_with_that_error(broker, node, server_env):
    """When printing a reading fails, as with python -m heimdall_server | head -1,
    the error says so, rather than blaming the broker."""
    server = ServerProcess(server_env, output_closed=True)
    try:
        server.wait_for(SUBSCRIBED)
        publish(broker, node, node.next_reading())
        assert server.wait_for_exit() == 1
        server.wait_for("could not handle a reading")
        assert not any("cannot reach the broker" in line for line in server.lines)
    finally:
        server.stop()


def test_ca_file_that_is_not_a_certificate_is_a_clear_error(broker, node, influx_env, tmp_path):
    """An MQTT_CA_FILE that exists but holds no certificate stops the server
    with an error naming the file, not a traceback."""
    not_a_certificate = tmp_path / "ca.crt"
    not_a_certificate.write_text("not a certificate\n")
    env = broker.write_server_env(
        tmp_path / "server.env", node, **influx_env, MQTT_CA_FILE=str(not_a_certificate)
    )
    server = ServerProcess(env)
    assert server.wait_for_exit() == 1
    server.wait_for("is not a CA certificate")
    assert not any("Traceback" in line for line in server.lines)
