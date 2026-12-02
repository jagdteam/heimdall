"""Tests that the server confirms each reading to the broker only once it has
been handled (decision 0016 in the team brain), against a real broker of
their own: a reading the server stopped before storing comes back after a
restart, a handled one never does, readings are handed on in order and only
once across a reconnect, and a confirmation never lands on the wrong reading."""

import threading
import time
from pathlib import Path

from heimdall_server.settings import Settings
from heimdall_server.subscriber import (
    AnotherServerError,
    NotStored,
    ReadingHandlerError,
    ReadingSubscriber,
)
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

    def __init__(self, broker: Broker, handler, on_drone_state=None) -> None:
        """Starts the subscriber, with on_drone_state if given, and waits until
        the broker takes its subscription."""
        settings = Settings.from_env(
            {
                "MQTT_HOST": broker.host,
                "MQTT_PORT": str(broker.port),
                "MQTT_PASSWORD": broker.passwords["server"],
                "MQTT_CA_FILE": str(broker.ca_file),
                # Settings needs both key paths; the subscriber reads neither.
                "NODE_PUBLIC_KEY_PATH": "keys/node-01.pub",
                "SERVER_PRIVATE_KEY_PATH": "keys/server.pem",
            },
            Path.cwd(),
        )
        self.subscriber = ReadingSubscriber(settings, handler, on_drone_state=on_drone_state)
        self.error: Exception | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        assert self.subscriber.subscribed.wait(15), "the broker never took the subscription"

    def _run(self) -> None:
        """Runs the subscriber, keeping the error it stops with, if any."""
        try:
            self.subscriber.run()
        except Exception as error:
            self.error = error

    def stop(self) -> None:
        """Asks the subscriber to stop, as Ctrl-C does, and waits until it has."""
        self.subscriber.request_stop()
        self.thread.join(30)
        assert not self.thread.is_alive(), "the subscriber did not stop"

    def reconnected_after(self, action) -> None:
        """Runs action, which drops the connection, and waits until the
        subscriber has logged in and subscribed again."""
        self.subscriber.subscribed.clear()
        action()
        assert self.subscriber.subscribed.wait(30), "the subscriber never subscribed again"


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


def wait_until(condition, timeout: float = 15) -> bool:
    """Waits until condition() is true, and returns whether it became true in time."""
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.05)
    return condition()


def test_readings_waiting_across_a_broker_restart_are_handed_on_once(own_broker):
    """After a reconnect the broker sends every reading not yet confirmed
    again, including those already waiting in the server. Each is handed on
    once: a copy of one already handled is confirmed without being handed on,
    so the checks never see an older reading after a newer one, which they
    would drop as a replay."""
    release = threading.Event()
    handled: list[bytes] = []

    def slow(topic: str, payload: bytes) -> None:
        """Holds the first reading, as a slow InfluxDB would, while the others wait behind it."""
        handled.append(payload)
        if len(handled) == 1:
            release.wait(60)

    running = Running(own_broker, slow)
    try:
        sent = publish(own_broker, FakeNode(), count=3)
        assert wait_until(lambda: len(handled) == 1)
        time.sleep(1)
        running.reconnected_after(lambda: own_broker.compose("restart", "mosquitto"))
        release.set()
        time.sleep(3)
        assert handled == sent
    finally:
        release.set()
        running.stop()
    later = Recorder()
    second = Running(own_broker, later)
    try:
        time.sleep(1)
        assert later.payloads == []
    finally:
        second.stop()


def test_a_reading_is_never_confirmed_for_another_after_the_broker_lost_the_session(own_broker):
    """A broker that comes back without the server's session, such as with
    its data wiped, numbers its messages from the start again. Confirming a
    reading from before the loss must not confirm a newer one with the same
    number that is not handled yet, or that one would be lost."""
    release = threading.Event()
    node = FakeNode()
    fresh: list[bytes] = []

    def handler(topic: str, payload: bytes) -> None:
        """Holds the first reading until the broker is back, and cannot store the fresh one."""
        if payload in fresh:
            running.subscriber.stopping.wait()
            raise NotStored
        release.wait(60)

    running = Running(own_broker, handler)
    try:
        publish(own_broker, node)
        time.sleep(1)

        def wipe() -> None:
            """Removes the broker with its saved sessions and starts it afresh."""
            own_broker.compose("down", "-v")
            own_broker.compose("up", "-d", "mosquitto")
            own_broker.wait_until_ready()

        running.reconnected_after(wipe)
        fresh.extend(publish(own_broker, node))
        time.sleep(1)
        release.set()
        time.sleep(1)
    finally:
        release.set()
        running.stop()
    recorder = Recorder()
    second = Running(own_broker, recorder)
    try:
        assert recorder.wait_for(1) == fresh
    finally:
        second.stop()


def test_a_server_taken_over_does_not_log_back_in_while_it_stops(own_broker):
    """A server another one took the session from stops without logging in
    again, even while it finishes a slow reading, so the new one keeps running."""
    entered = threading.Event()

    def slow(topic: str, payload: bytes) -> None:
        """Takes as long as a slow InfluxDB call, and does not stop early."""
        entered.set()
        time.sleep(4)

    first = Running(own_broker, slow)
    publish(own_broker, FakeNode())
    assert entered.wait(15)
    second = Running(own_broker, Recorder())
    try:
        first.thread.join(30)
        assert isinstance(first.error, AnotherServerError)
        time.sleep(3)
        assert second.thread.is_alive(), f"the new server stopped: {second.error!r}"
    finally:
        second.stop()


def test_a_handler_that_gives_up_while_the_server_runs_stops_the_server(own_broker):
    """NotStored only means the server is stopping. Raised at any other time,
    it stops the server with an error, rather than leaving it running with
    nothing handed on and nothing said."""

    def gives_up(topic: str, payload: bytes) -> None:
        """Gives up on a reading although nothing asked the server to stop."""
        raise NotStored

    running = Running(own_broker, gives_up)
    try:
        publish(own_broker, FakeNode())
        running.thread.join(15)
        assert isinstance(running.error, ReadingHandlerError)
    finally:
        if running.thread.is_alive():
            running.stop()
