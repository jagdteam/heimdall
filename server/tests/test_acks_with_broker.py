"""Tests of the server's acks through the real broker: with the fake node
publishing, a signed ack arrives on the node's ack topic for each accepted
reading, with the node's state worked out right after it, and the state is
stored every 5 s. They need Docker; conftest.py and influxdb_setup.py start
and remove the broker and InfluxDB."""

import json
import queue
import time
from datetime import UTC, datetime

import pytest
from cryptography.hazmat.primitives import serialization

from heimdall_server import jws
from tests.conftest import Broker, ServerProcess
from tests.fake_node import AckListener, FakeNode
from tests.influxdb_setup import stored_points

SUBSCRIBED = "subscribed to heimdall/v1/node/+/reading"


@pytest.fixture
def node() -> FakeNode:
    """The fake node-01, whose public key the server is given."""
    return FakeNode()


@pytest.fixture
def server_env(broker: Broker, node: FakeNode, influx_env, tmp_path):
    """A .env for a server that knows the fake node and signs acks with a throwaway key."""
    return broker.write_server_env(tmp_path / "server.env", node, **influx_env)


def listen(broker: Broker, node: FakeNode) -> AckListener:
    """Listens on the fake node's ack topic as the node."""
    return AckListener(
        node.node_id, broker.host, broker.port, broker.ca_file, broker.passwords["node-01"]
    )


def send(acks: AckListener, node: FakeNode, **changes: object) -> dict:
    """Signs the node's next reading with the given fields changed, publishes
    it on the node's one connection, and returns its body."""
    fields = json.loads(node.reading_body())
    fields.update(changes)
    acks.publish(node.sign(json.dumps(fields, separators=(",", ":")).encode()))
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
            sent = send(acks, node)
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
    """Unarmed, tamper, and rejecting each reach the node in the ack of the
    reading that caused them, and a re-armed fresh reading stays tamper, held
    until an operator clears it.
    (Stale is in test_handling.py: here, the reset each test starts with
    drops a reading old enough to be stale as a replay.)"""
    server = ServerProcess(server_env)
    try:
        server.wait_for(SUBSCRIBED)
        with listen(broker, node) as acks:
            send(acks, node, armed=False, tilt_deg=None)
            assert checked_ack(acks, server_env)["state"] == "unarmed"
            send(acks, node, tamper=True)
            assert checked_ack(acks, server_env)["state"] == "tamper"
            send(acks, node)
            assert checked_ack(acks, server_env)["state"] == "tamper"
            # A message that fails a check makes the node rejecting for 60 s.
            acks.publish("not.a.jws")
            server.wait_for("dropped a message from node-01: malformed")
            send(acks, node)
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
                acks.publish(reading)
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


def states_since(influxdb, since: datetime) -> list[tuple[str, float | None]]:
    """node-01's stored states from since on, as (state, age_s), oldest first."""
    points = sorted(stored_points(influxdb, "node_state", "node-01"), key=lambda p: p["_time"])
    return [(p["state"], p.get("age_s")) for p in points if p["_time"] >= since]


def test_the_running_server_stores_the_node_state_every_5_s(broker, node, server_env, influxdb):
    """From its start the server stores node-01's state every 5 s: stale with
    no age before a reading, then ok with the reading's age once one is accepted."""
    since = datetime.now(UTC)
    server = ServerProcess(server_env)
    try:
        server.wait_for(SUBSCRIBED)
        # The first tick waits on reading node-01 back from InfluxDB, which can
        # take longer than the reading's round trip; send once it is stored.
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not states_since(influxdb, since):
            time.sleep(0.2)
        with listen(broker, node) as acks:
            send(acks, node)
            checked_ack(acks, server_env)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline and not any(
            state == "ok" for state, _ in states_since(influxdb, since)
        ):
            time.sleep(0.5)
        states = states_since(influxdb, since)
        assert states[0] == ("stale", None)
        ok_ages = [age for state, age in states if state == "ok"]
        assert ok_ages and 0 <= ok_ages[0] < 6
    finally:
        assert server.stop() == 0
