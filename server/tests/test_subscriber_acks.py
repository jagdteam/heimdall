"""Tests that the server confirms each reading to the broker only once it has
been handled (decision 0016 in the team brain), against a real broker of
their own: a reading the server stopped before storing comes back after a
restart, a handled one never does, and readings are handed on in order."""

import threading
import time
from pathlib import Path

from heimdall_server.settings import Settings
from heimdall_server.subscriber import NotStored, ReadingSubscriber
from tests.conftest import Broker
from tests.fake_node import FakeNode


class Recorder:
    """A handler that keeps every payload it is handed, in order."""

    def __init__(self) -> None:
        """Starts with nothing received."""
        self.payloads: list[bytes] = []

    def __call__(self, topic: str, payload: bytes) -> None:
        """Keeps the payload."""
        self.payloads.append(payload)

    def wait_for(self, count: int, timeout: float = 15) -> list[bytes]:
        """Waits until count payloads have arrived and returns them all."""
        deadline = time.monotonic() + timeout
        while len(self.payloads) < count and time.monotonic() < deadline:
            time.sleep(0.05)
        return self.payloads


class Running:
    """A subscriber running in a thread of its own, as the server runs it."""

    def __init__(self, broker: Broker, handler) -> None:
        """Starts the subscriber and waits until the broker takes its subscription."""
        settings = Settings.from_env(
            {
                "MQTT_HOST": broker.host,
                "MQTT_PORT": str(broker.port),
                "MQTT_PASSWORD": broker.passwords["server"],
                "MQTT_CA_FILE": str(broker.ca_file),
            },
            Path.cwd(),
        )
        self.subscriber = ReadingSubscriber(settings, handler)
        self.thread = threading.Thread(target=self.subscriber.run, daemon=True)
        self.thread.start()
        assert self.subscriber.subscribed.wait(15), "the broker never took the subscription"

    def stop(self) -> None:
        """Asks the subscriber to stop, as Ctrl-C does, and waits until it has."""
        self.subscriber.request_stop()
        self.thread.join(30)
        assert not self.thread.is_alive(), "the subscriber did not stop"


def publish(broker: Broker, node: FakeNode, count: int = 1) -> list[bytes]:
    """Publishes count signed readings from the fake node and returns them as bytes."""
    sent = []
    for _ in range(count):
        message = node.next_reading()
        node.publish(broker.host, broker.port, broker.ca_file, broker.passwords["node-01"], message)
        sent.append(message.encode("ascii"))
    return sent


def test_a_reading_not_stored_before_a_stop_comes_back_after_the_restart(own_broker):
    """A reading the server could not store before it stopped is never
    confirmed, so the broker sends it again to the restarted server."""
    received = threading.Event()

    def stuck(topic: str, payload: bytes) -> None:
        """Takes the reading but cannot store it, as with InfluxDB down, until the server stops."""
        received.set()
        first.subscriber.stopping.wait()
        raise NotStored

    first = Running(own_broker, stuck)
    [sent] = publish(own_broker, FakeNode())
    assert received.wait(15)
    first.stop()
    recorder = Recorder()
    second = Running(own_broker, recorder)
    try:
        assert recorder.wait_for(1) == [sent]
    finally:
        second.stop()


def test_a_handled_reading_is_confirmed_and_never_comes_back(own_broker):
    """Readings handed on are handed on in the order they came and confirmed,
    so a restarted server gets only what is new."""
    node = FakeNode()
    recorder = Recorder()
    first = Running(own_broker, recorder)
    sent = publish(own_broker, node, count=3)
    assert recorder.wait_for(3) == sent
    first.stop()
    later = Recorder()
    second = Running(own_broker, later)
    try:
        newer = publish(own_broker, node)
        assert later.wait_for(1) == newer
        time.sleep(1)
        assert later.payloads == newer
    finally:
        second.stop()
