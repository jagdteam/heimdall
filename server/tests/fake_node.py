"""A stand-in for the real node, for tests: builds and signs readings exactly as
docs/data-schema.md defines them, and publishes them to the broker as node-01.

It signs with a throwaway P-256 key made fresh for each FakeNode, never
written to disk, so no test key can be mistaken for a real node's key.
"""

import base64
import json
import queue
import ssl
import time
from pathlib import Path

import paho.mqtt.client as mqtt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

# The JWS header every message carries: base64url of {"alg":"ES256"}. Receivers
# compare it as a fixed string, so it is a constant here too.
JWS_HEADER = "eyJhbGciOiJFUzI1NiJ9"


def base64url(data: bytes) -> str:
    """Encodes bytes as base64url without = padding, as JWS requires."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def sign_jws(key: ec.EllipticCurvePrivateKey, body: bytes) -> str:
    """Signs the given body bytes and returns the compact JWS: header.body.signature.

    The node's chip signs the SHA-256 digest of the signing input; signing
    the input with ECDSA over SHA-256 here gives the same signature. The
    signature is r then s, 32 bytes each, as the ATECC608A returns it.
    """
    signing_input = f"{JWS_HEADER}.{base64url(body)}"
    der = key.sign(signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"{signing_input}.{base64url(raw)}"


class FakeNode:
    """One fake node: its id, boot counter, reading counter, and signing key."""

    def __init__(self, node_id: str = "node-01", boot: int = 1) -> None:
        """Makes a node that starts at reading 0 of the given boot, with a new key."""
        self.node_id = node_id
        self.boot = boot
        self.seq = 0
        self._booted_at = time.monotonic()
        self._key = ec.generate_private_key(ec.SECP256R1())

    @property
    def public_key(self) -> ec.EllipticCurvePublicKey:
        """The public half of this node's key, for checking its signatures."""
        return self._key.public_key()

    def public_key_pem(self) -> bytes:
        """The public half of this node's key as a PEM file's contents, as the
        server reads it from NODE_PUBLIC_KEY_PATH."""
        return self.public_key.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )

    def reading_body(self) -> bytes:
        """Builds the next reading's body as compact JSON, then counts it.

        Field order and names follow the schema's Reading table. The sensor
        values are fixed, plausible numbers: tests care about the format, not the weather.
        """
        body = {
            "v": 1,
            "node": self.node_id,
            "boot": self.boot,
            "seq": self.seq,
            "ts": time.time_ns() // 1_000_000,
            "up_ms": int((time.monotonic() - self._booted_at) * 1000),
            "p_hpa": 1009.842,
            "temp_c": 21.63,
            "tilt_deg": 0.2,
            "armed": True,
            "tamper": False,
        }
        self.seq += 1
        # separators with no spaces, as the schema's "no spaces" rule asks.
        return json.dumps(body, separators=(",", ":")).encode("ascii")

    def sign(self, body: bytes) -> str:
        """Signs the given body bytes with this node's key and returns the compact JWS."""
        return sign_jws(self._key, body)

    def next_reading(self) -> str:
        """Builds, counts, and signs the next reading."""
        return self.sign(self.reading_body())

    def publish(self, host: str, port: int, ca_file: Path, password: str, message: str) -> None:
        """Publishes one message to this node's reading topic at QoS 1 over TLS.

        Waits for the broker's PUBACK, so the message is with the broker
        before this returns, and raises if the broker refuses or never answers.
        """
        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"fake-{self.node_id}",
            protocol=mqtt.MQTTv311,
        )
        client.tls_set(ca_certs=str(ca_file), tls_version=ssl.PROTOCOL_TLS_CLIENT)
        client.username_pw_set(self.node_id, password)
        client.connect(host, port)
        client.loop_start()
        try:
            info = client.publish(f"heimdall/v1/node/{self.node_id}/reading", message, qos=1)
            info.wait_for_publish(timeout=10)
            if not info.is_published():
                raise RuntimeError(f"broker did not acknowledge the reading from {self.node_id}")
        finally:
            client.disconnect()
            client.loop_stop()


class AckListener:
    """Logs in as a node, subscribes to its ack topic, and collects every ack
    that arrives, as the node's firmware would receive them. Use it in a with block.
    The broker gives each login one session (use_username_as_clientid), so a
    second connection as the same node would push this one off: while it is
    open, publish the node's readings through it, on one connection, as the
    firmware does."""

    def __init__(self, node_id: str, host: str, port: int, ca_file: Path, password: str) -> None:
        """Prepares the login; nothing connects until the with block starts."""
        self._topic = f"heimdall/v1/node/{node_id}/ack"
        self._reading_topic = f"heimdall/v1/node/{node_id}/reading"
        self._where = (host, port)
        self._subscribed = queue.Queue()
        self._acks: queue.Queue[str] = queue.Queue()
        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=node_id,
            protocol=mqtt.MQTTv311,
        )
        self._client.tls_set(ca_certs=str(ca_file), tls_version=ssl.PROTOCOL_TLS_CLIENT)
        self._client.username_pw_set(node_id, password)
        self._client.on_connect = lambda client, *_: client.subscribe(self._topic, qos=0)
        self._client.on_subscribe = lambda *_: self._subscribed.put(True)
        self._client.on_message = lambda _c, _u, message: self._acks.put(message.payload.decode())

    def __enter__(self) -> "AckListener":
        """Connects and waits until the broker has the subscription, so no ack is missed."""
        self._client.connect(*self._where)
        self._client.loop_start()
        self._subscribed.get(timeout=10)
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Disconnects."""
        self._client.disconnect()
        self._client.loop_stop()

    def next_ack(self, timeout: float = 10) -> str:
        """Returns the next ack to arrive, as its compact JWS, waiting up to timeout seconds."""
        return self._acks.get(timeout=timeout)

    def publish(self, message: str) -> None:
        """Publishes one message to the node's reading topic at QoS 1 on this
        connection, and waits for the broker's PUBACK, as FakeNode.publish does."""
        info = self._client.publish(self._reading_topic, message, qos=1)
        info.wait_for_publish(timeout=10)
        if not info.is_published():
            raise RuntimeError(f"broker did not acknowledge the message on {self._reading_topic}")
