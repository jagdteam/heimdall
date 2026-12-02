"""Tests for the MQTT side of the feed, with no broker and no network: what it
subscribes to, that it hands messages on, and that it never shows the password."""

import datetime
import logging
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID

from heimdall_drone.feed_client import (
    ALTITUDE_TOPIC,
    NODE_STATE_TOPIC,
    BrokerSettings,
    FeedClient,
)
from tests.signing import throwaway_key

# A made-up password for the tests, which no broker has.
LOGIN_TEXT = "not-a-real-value"


@pytest.fixture
def ca_file(tmp_path):
    """A throwaway self-signed certificate to stand in for the broker's CA."""
    key = throwaway_key()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-ca")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    path = tmp_path / "ca.crt"
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return path


class FakeBroker:
    """Stands in for paho's client in a callback: keeps what was subscribed."""

    def __init__(self) -> None:
        """Starts with nothing subscribed."""
        self.subscribed: list[tuple[str, int]] = []

    def subscribe(self, topics) -> None:
        """Keeps the (topic, QoS) pairs asked for."""
        self.subscribed += topics


def client(ca_file, on_message=lambda topic, payload: None) -> FeedClient:
    """A client for a made-up broker, not started."""
    return FeedClient(BrokerSettings("broker.invalid", 8883, ca_file, LOGIN_TEXT), on_message)


def test_the_password_is_never_in_what_the_settings_print(ca_file):
    """A log line or traceback that shows the settings shows no password."""
    assert LOGIN_TEXT not in repr(BrokerSettings("broker.invalid", 8883, ca_file, LOGIN_TEXT))


def test_a_wrong_ca_path_is_found_at_the_start(tmp_path):
    """Not a silent retry loop: the missing CA file raises when the client is made."""
    with pytest.raises(OSError):
        FeedClient(BrokerSettings("broker.invalid", 8883, tmp_path / "none.crt", LOGIN_TEXT), print)


def test_it_subscribes_to_the_node_state_and_the_drones_altitude_at_qos_0(ca_file):
    """Both topics, QoS 0, and again on every connect, since a reconnect loses the subscription."""
    feed, broker = client(ca_file), FakeBroker()
    ok = SimpleNamespace(is_failure=False)
    feed._handle_connect(broker, None, None, ok, None)
    feed._handle_connect(broker, None, None, ok, None)
    assert broker.subscribed == [(NODE_STATE_TOPIC, 0), (ALTITUDE_TOPIC, 0)] * 2
    assert NODE_STATE_TOPIC == "heimdall/v1/node/+/state"
    assert ALTITUDE_TOPIC == "heimdall/v1/drone/tello-01/altitude"
    assert feed.connected


def test_a_refused_login_subscribes_to_nothing_and_logs_no_password(ca_file, caplog):
    """The refusal is logged with the login name, never the password."""
    feed, broker = client(ca_file), FakeBroker()
    refused = SimpleNamespace(is_failure=True, __str__=lambda self: "Not authorized")
    with caplog.at_level(logging.ERROR):
        feed._handle_connect(broker, None, None, refused, None)
    assert broker.subscribed == [] and not feed.connected
    assert "floor-view" in caplog.text and LOGIN_TEXT not in caplog.text


def test_each_message_is_handed_on_with_its_topic_and_bytes(ca_file):
    """The feed gets the topic and the raw payload to check."""
    got = []
    feed = client(ca_file, lambda topic, payload: got.append((topic, payload)))
    message = SimpleNamespace(topic=NODE_STATE_TOPIC, payload=bytearray(b"abc"))
    feed._handle_message(None, None, message)
    assert got == [(NODE_STATE_TOPIC, b"abc")]


def test_a_failure_in_the_feed_is_logged_and_raised_never_hidden(ca_file, caplog):
    """An error in handling a message is not swallowed."""

    def broken(topic, payload):
        """Always fails."""
        raise RuntimeError("boom")

    feed = client(ca_file, broken)
    message = SimpleNamespace(topic=NODE_STATE_TOPIC, payload=b"secret-looking-body")
    with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError):
        feed._handle_message(None, None, message)
    assert NODE_STATE_TOPIC in caplog.text and "secret-looking-body" not in caplog.text
