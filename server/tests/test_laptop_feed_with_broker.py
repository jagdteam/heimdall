"""Tests of what the running server sends the drone laptop (docs/data-schema.md,
Server to drone laptop), with the real broker, its real access rules, a real
InfluxDB, the fake node, and the fake laptop logged in as tello-01: the
laptop hears each node's state and each live altitude, every one signed with
the server's key. They need Docker; conftest.py starts and removes the
broker and InfluxDB."""

import json
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization

from heimdall_server import jws
from tests.conftest import Broker, ServerProcess
from tests.fake_drone import FakeDrone
from tests.fake_node import FakeNode
from tests.test_live_drone_with_broker import DRONE_SUBSCRIBED, fly, server_env

NODE_STATE_TOPIC = "heimdall/v1/node/node-01/state"
ALTITUDE_TOPIC = "heimdall/v1/drone/tello-01/altitude"


@pytest.fixture
def laptop(own_broker: Broker):
    """The fake laptop logged in to the broker as tello-01."""
    fake = FakeDrone()
    fake.connect(
        own_broker.host, own_broker.port, own_broker.ca_file, own_broker.passwords["tello-01"]
    )
    yield fake
    fake.disconnect()


def heard_bodies(laptop: FakeDrone, topic: str, server_pub: Path) -> list[dict]:
    """The body of every message the laptop heard on topic, each checked first
    against the server's public key, as the laptop checks them."""
    key = serialization.load_pem_public_key(server_pub.read_bytes())
    bodies = []
    for heard_topic, payload in list(laptop.heard):
        if heard_topic != topic:
            continue
        parts = jws.split(payload)
        assert jws.verifies(key, parts), f"a message on {topic} is not the server's"
        bodies.append(json.loads(parts.body))
    return bodies


def wait_for_an_ok_node_state(laptop: FakeDrone, server_pub: Path) -> None:
    """Waits up to 7 s, past the next 5 s tick, for an ok node state to reach the laptop."""
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        if any(b["state"] == "ok" for b in heard_bodies(laptop, NODE_STATE_TOPIC, server_pub)):
            return
        time.sleep(0.2)


def test_the_laptop_hears_signed_node_states_and_live_altitudes(
    own_broker: Broker, influx_env, laptop, tmp_path
):
    """With the node ok and a live flight, the laptop hears node-01's ok state
    and the flight's altitudes, all signed by the server, corrected, 2 m below
    the 3 m ceiling at the top, as the schema's tables lay them out."""
    node = FakeNode()
    env = server_env(own_broker, node, laptop, influx_env, tmp_path)
    laptop.listen()
    server = ServerProcess(env)
    try:
        server.wait_for(DRONE_SUBSCRIBED)
        password = own_broker.passwords["node-01"]
        node.publish(
            own_broker.host, own_broker.port, own_broker.ca_file, password, node.next_reading()
        )
        server.wait_for("acked ok")
        fly(laptop)
        server.wait_for("tello-01 took off", timeout=10)
        wait_for_an_ok_node_state(laptop, tmp_path / "server.pub")
    finally:
        assert server.stop() == 0
    states = heard_bodies(laptop, NODE_STATE_TOPIC, tmp_path / "server.pub")
    ok = [body for body in states if body["state"] == "ok"]
    assert ok, states
    assert list(ok[-1]) == ["v", "node", "ts", "state", "age_s"]
    assert ok[-1]["node"] == "node-01" and ok[-1]["age_s"] is not None
    altitudes = heard_bodies(laptop, ALTITUDE_TOPIC, tmp_path / "server.pub")
    assert len(altitudes) >= 5, altitudes
    fields = ["v", "drone", "ts", "alt_m", "corrected", "ceiling_margin_m", "ceiling_alert"]
    assert list(altitudes[-1]) == fields
    assert all(body["corrected"] is True for body in altitudes)
    assert altitudes[0]["alt_m"] == 0.0
    assert altitudes[-1]["alt_m"] == 1.0
    assert altitudes[-1]["ceiling_margin_m"] == 2.0
    assert all(body["ceiling_alert"] is False for body in altitudes)
