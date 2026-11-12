"""Tests of the server's acks through the real broker: with the fake node
publishing, a signed ack arrives on the node's ack topic for each accepted
reading, with the node's state worked out right after it. They need Docker;
conftest.py starts and removes the broker."""

import json
import queue
import time

import pytest
from cryptography.hazmat.primitives import serialization

from heimdall_server import jws
from tests.conftest import Broker, ServerProcess
from tests.fake_node import AckListener, FakeNode

SUBSCRIBED = "subscribed to heimdall/v1/node/+/reading"


@pytest.fixture
def node() -> FakeNode:
    """The fake node-01, whose public key the server is given."""
    return FakeNode()


@pytest.fixture
def server_env(broker: Broker, node: FakeNode, tmp_path):
    """A .env for a server that knows the fake node and signs acks with a throwaway key."""
    return broker.write_server_env(tmp_path / "server.env", node)


def listen(broker: Broker, node: FakeNode) -> AckListener:
    """Listens on the fake node's ack topic as the node."""
    return AckListener(
        node.node_id, broker.host, broker.port, broker.ca_file, broker.passwords["node-01"]
    )


def send(broker: Broker, node: FakeNode, **changes: object) -> dict:
    """Signs and publishes the node's next reading with the given fields
    changed, and returns its body."""
    fields = json.loads(node.reading_body())
    fields.update(changes)
    message = node.sign(json.dumps(fields, separators=(",", ":")).encode())
    node.publish(broker.host, broker.port, broker.ca_file, broker.passwords["node-01"], message)
    return fields


def checked_ack(acks: AckListener, server_env) -> dict:
    """Waits for the next ack, checks its signature against the server's
    public key (server.pub, next to the env file), and returns its body."""
    public_key = serialization.load_pem_public_key((server_env.parent / "server.pub").read_bytes())
    parts = jws.split(acks.next_ack().encode())
    assert jws.verifies(public_key, parts), "the ack does not verify against server.pub"
    return json.loads(parts.body)


def test_an_accepted_reading_gets_a_signed_ok_ack(broker, node, server_env):
    """An armed, untouched, fresh reading gets one ack with state ok, which
    verifies against the server's public key and names the reading."""
    server = ServerProcess(server_env)
    try:
        server.wait_for(SUBSCRIBED)
        with listen(broker, node) as acks:
            sent = send(broker, node)
            ack = checked_ack(acks, server_env)
        assert ack == {
            "v": 1,
            "node": "node-01",
            "boot": sent["boot"],
            "seq": sent["seq"],
            "state": "ok",
        }
        server.wait_for(f"seq {sent['seq']} at ")
    finally:
        assert server.stop() == 0


def test_each_ack_carries_the_state_after_its_reading(broker, node, server_env):
    """Unarmed, tamper, stale, and rejecting each reach the node in the ack of
    the reading that caused them, and a re-armed fresh reading goes back to ok."""
    server = ServerProcess(server_env)
    try:
        server.wait_for(SUBSCRIBED)
        with listen(broker, node) as acks:
            send(broker, node, armed=False, tilt_deg=None)
            assert checked_ack(acks, server_env)["state"] == "unarmed"
            send(broker, node, tamper=True)
            assert checked_ack(acks, server_env)["state"] == "tamper"
            send(broker, node)
            assert checked_ack(acks, server_env)["state"] == "ok"
            # Taken 20 s ago, as a reading the node buffered through an outage.
            send(broker, node, ts=int(time.time() * 1000) - 20_000)
            assert checked_ack(acks, server_env)["state"] == "stale"
            # A message that fails a check makes the node rejecting for 60 s.
            node.publish(
                broker.host, broker.port, broker.ca_file, broker.passwords["node-01"], "not.a.jws"
            )
            server.wait_for("dropped a message from node-01: malformed")
            send(broker, node)
            assert checked_ack(acks, server_env)["state"] == "rejecting"
    finally:
        assert server.stop() == 0


def test_a_dropped_message_gets_no_ack(broker, node, server_env):
    """Only accepted readings are acked: a resend of the last one gets nothing."""
    server = ServerProcess(server_env)
    try:
        server.wait_for(SUBSCRIBED)
        with listen(broker, node) as acks:
            reading = node.next_reading()
            for _ in range(2):
                node.publish(
                    broker.host, broker.port, broker.ca_file, broker.passwords["node-01"], reading
                )
            checked_ack(acks, server_env)
            server.wait_for("dropped a message from node-01: duplicate")
            with pytest.raises(queue.Empty):
                acks.next_ack(timeout=2)
    finally:
        assert server.stop() == 0


def test_server_stops_with_an_error_when_its_private_key_is_missing(broker, node, tmp_path):
    """Without its private key the server cannot sign acks, so it refuses to start."""
    missing = str(tmp_path / "keys" / "server.pem")
    env = broker.write_server_env(tmp_path / "server.env", node, SERVER_PRIVATE_KEY_PATH=missing)
    server = ServerProcess(env)
    assert server.wait_for_exit() == 1
    server.wait_for("SERVER_PRIVATE_KEY_PATH: no server private key")
