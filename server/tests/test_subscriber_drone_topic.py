"""Tests that a drone state never reaches the reading handler. The server's
session never expires, so the broker keeps every subscription it ever took:
after a run with DRONE_PUBLIC_KEY_PATH set, a run without it would still be
sent drone states unless it unsubscribes, and each one handled as a reading
would be stored as a node_reject (docs/issue-log.md)."""

import time
from pathlib import Path
from types import SimpleNamespace

import paho.mqtt.client as mqtt

from heimdall_server.subscriber import ReadingSubscriber
from tests.fake_drone import FakeDrone
from tests.fake_node import FakeNode
from tests.test_subscriber_acks import Recorder, Running, publish

DRONE_TOPIC = b"heimdall/v1/drone/tello-01/state"


def test_without_on_drone_state_a_drone_state_is_not_queued_as_a_reading(monkeypatch):
    """A drone state that still arrives on a subscriber with no drone handler
    is left out, never queued for the reading handler."""
    # No broker here, so no CA file to load and no real login.
    monkeypatch.setattr(mqtt.Client, "tls_set", lambda *args, **kwargs: None)
    settings = SimpleNamespace(ca_file=Path("ca.crt"), mqtt_password=None)
    subscriber = ReadingSubscriber(settings, Recorder())
    subscriber._handle_message(None, None, mqtt.MQTTMessage(topic=DRONE_TOPIC))
    assert subscriber._inbox.empty()


def test_a_run_without_a_drone_handler_is_not_sent_drone_states(own_broker):
    """A subscriber with no drone handler, on the session a drone-subscribed
    run left behind, hands on the node's reading and no drone state."""
    first = Running(own_broker, Recorder(), on_drone_state=lambda topic, payload: None)
    first.stop()
    recorder = Recorder()
    second = Running(own_broker, recorder)
    drone = FakeDrone()
    drone.connect(
        own_broker.host, own_broker.port, own_broker.ca_file, own_broker.passwords["tello-01"]
    )
    try:
        drone.publish(drone.sign(drone.state_body(0, 40.0, 0)))
        sent = publish(own_broker, FakeNode())
        recorder.wait_for(1)
        time.sleep(1)
        assert recorder.payloads == sent
    finally:
        drone.disconnect()
        second.stop()
