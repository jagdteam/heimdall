"""A stand-in for the drone laptop, for tests: builds and signs drone states
exactly as docs/data-schema.md (Drone state) defines them, and publishes them
to the broker as tello-01. It can also listen, as the laptop does, for the
server's signed node state and drone altitude. The real laptop is
Gjallarhorn; this one only sends made-up states and never talks to a Tello.

It signs with a throwaway P-256 key made fresh for each FakeDrone, never
written to disk, so no test key can be mistaken for the laptop's real key.
"""

import json
import ssl
import time
from pathlib import Path

import paho.mqtt.client as mqtt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tests.fake_node import sign_jws


class FakeDrone:
    """One fake drone laptop: the drone id and the laptop's signing key."""

    def __init__(self, drone_id: str = "tello-01") -> None:
        """Makes a laptop for the given drone, with a new key."""
        self.drone_id = drone_id
        self._key = ec.generate_private_key(ec.SECP256R1())
        self._client: mqtt.Client | None = None
        # Every message heard on the laptop's topics, as (topic, payload).
        self.heard: list[tuple[str, bytes]] = []

    @property
    def public_key(self) -> ec.EllipticCurvePublicKey:
        """The public half of the laptop's key, for checking its signatures."""
        return self._key.public_key()

    def public_key_pem(self) -> bytes:
        """The public half of the laptop's key as a PEM file's contents, as the
        server reads it from DRONE_PUBLIC_KEY_PATH."""
        return self.public_key.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )

    def state_body(self, motor_s: int, baro_m: float, h_cm: int, ts: int | None = None) -> dict:
        """One drone state body as a dict, stamped now unless ts says otherwise,
        with the schema's field names and the example's battery and floor values."""
        return {
            "v": 1,
            "drone": self.drone_id,
            "ts": time.time_ns() // 1_000_000 if ts is None else ts,
            "baro_m": baro_m,
            "h_cm": h_cm,
            "tof_cm": 10 if h_cm == 0 else h_cm + 10,
            "bat_pct": 87,
            "motor_s": motor_s,
        }

    def sign(self, fields: dict | bytes) -> str:
        """Signs a body as the laptop would: a dict as compact JSON, bytes as they are."""
        if isinstance(fields, dict):
            fields = json.dumps(fields, separators=(",", ":")).encode("ascii")
        return sign_jws(self._key, fields)

    def connect(self, host: str, port: int, ca_file: Path, password: str) -> None:
        """Logs in to the broker as the drone over TLS, as the laptop does."""
        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=self.drone_id,
            protocol=mqtt.MQTTv311,
        )
        self._client.tls_set(ca_certs=str(ca_file), tls_version=ssl.PROTOCOL_TLS_CLIENT)
        self._client.username_pw_set(self.drone_id, password)
        self._client.connect(host, port)
        self._client.loop_start()

    def listen(self) -> None:
        """Subscribes to every node's state and the drone's own altitude, as the
        laptop does, keeping each message in heard, and waits until the broker
        has taken the subscription."""
        assert self._client is not None, "connect first"
        self._client.on_message = lambda client, userdata, message: self.heard.append(
            (message.topic, message.payload)
        )
        topics = [
            ("heimdall/v1/node/+/state", 0),
            (f"heimdall/v1/drone/{self.drone_id}/altitude", 0),
        ]
        subscribed = []
        self._client.on_subscribe = lambda client, userdata, mid, codes, props: subscribed.append(
            codes
        )
        self._client.subscribe(topics)
        deadline = time.monotonic() + 10
        while not subscribed and time.monotonic() < deadline:
            time.sleep(0.05)
        assert subscribed, "the broker never took the laptop's subscription"
        assert not any(code.is_failure for code in subscribed[0]), subscribed[0]

    def publish(self, message: str) -> None:
        """Publishes one message on the drone's state topic at QoS 0, not
        retained, as the schema's drone state is, and waits until it is sent."""
        assert self._client is not None, "connect first"
        topic = f"heimdall/v1/drone/{self.drone_id}/state"
        info = self._client.publish(topic, message, qos=0, retain=False)
        info.wait_for_publish(timeout=10)

    def disconnect(self) -> None:
        """Logs out of the broker."""
        if self._client is not None:
            self._client.disconnect()
            self._client.loop_stop()
