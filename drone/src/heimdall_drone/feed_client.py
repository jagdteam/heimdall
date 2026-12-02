"""The drone laptop's MQTT connection to the broker, for the server's feed:
logs in as floor-view over TLS, subscribes to the node's state and the drone's
altitude at QoS 0, and hands every message to the Feed to check. It publishes
nothing, so the floor demo cannot send the server or the drone anything.

Nothing it logs holds the password or the body of any message.
"""

import logging
import ssl
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import paho.mqtt.client as mqtt

log = logging.getLogger(__name__)

# The floor demo's own read-only broker login (infra/mosquitto/acl). Not tello-01:
# the broker allows one connection per login, and Gjallarhorn publishes as tello-01.
USERNAME = "floor-view"
# The topics the server's feed uses (docs/data-schema.md); + is any one node id.
NODE_STATE_TOPIC = "heimdall/v1/node/+/state"
ALTITUDE_TOPIC = "heimdall/v1/drone/tello-01/altitude"
# Neither message is resent (QoS 0), since a newer one is always on its way.
QOS = 0
# How long to wait before trying again after a lost connection, in seconds.
RECONNECT_MIN_S, RECONNECT_MAX_S = 1, 10


@dataclass(frozen=True)
class BrokerSettings:
    """Where the broker is and how to log in. The password is hidden from
    repr, so a log line or traceback that shows these never shows it."""

    host: str
    port: int
    ca_file: Path
    password: str = field(repr=False)


class FeedClient:
    """Receives the server's feed from the broker on a thread of its own, and
    reconnects by itself, subscribing again each time, so the demo's video
    carries on while the broker is down."""

    def __init__(self, settings: BrokerSettings, on_message: Callable[[str, bytes], None]) -> None:
        """Prepares the client; nothing connects until start(). Raises
        ssl.SSLError or OSError when the CA file cannot be used, so a wrong
        path is found at the start and not as a silent retry."""
        self._settings = settings
        self._on_message = on_message
        self.connected = False
        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=USERNAME,
            protocol=mqtt.MQTTv311,
        )
        # Checks that the CA signed the broker's certificate and that it names the host.
        self._client.tls_set(ca_certs=str(settings.ca_file), tls_version=ssl.PROTOCOL_TLS_CLIENT)
        self._client.username_pw_set(USERNAME, settings.password)
        self._client.reconnect_delay_set(RECONNECT_MIN_S, RECONNECT_MAX_S)
        self._client.on_connect = self._handle_connect
        self._client.on_connect_fail = self._handle_connect_fail
        self._client.on_disconnect = self._handle_disconnect
        self._client.on_message = self._handle_message

    def start(self) -> None:
        """Starts connecting in the background and returns at once, whether or
        not the broker answers; it keeps trying until stop()."""
        self._client.connect_async(self._settings.host, self._settings.port)
        self._client.loop_start()

    def stop(self) -> None:
        """Disconnects and stops the background thread."""
        self._client.disconnect()
        self._client.loop_stop()

    def _handle_connect(self, client, userdata, flags, reason_code, properties) -> None:
        """Subscribes to the two topics once the broker accepts the login, and
        again after every reconnect. A refused login is logged, and paho
        tries again at its reconnect delay."""
        if reason_code.is_failure:
            log.error("the broker refused the login for %s: %s", USERNAME, reason_code)
            return
        self.connected = True
        log.info("connected to the broker at %s:%d", self._settings.host, self._settings.port)
        client.subscribe([(NODE_STATE_TOPIC, QOS), (ALTITUDE_TOPIC, QOS)])

    def _handle_connect_fail(self, client, userdata) -> None:
        """Logs a connection that could not be made; paho tries again by itself.
        A certificate the CA did not sign shows here too."""
        log.warning(
            "cannot reach the broker at %s:%d (will retry)",
            self._settings.host,
            self._settings.port,
        )

    def _handle_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        """Notes the lost connection; paho reconnects by itself."""
        self.connected = False
        log.warning("lost the broker connection: %s (will retry)", reason_code)

    def _handle_message(self, client, userdata, message: mqtt.MQTTMessage) -> None:
        """Hands one message to the Feed. A Feed error is logged with context
        and raised again so it is never hidden."""
        try:
            self._on_message(message.topic, bytes(message.payload))
        except Exception:
            log.exception("the feed could not handle a message on %s", message.topic)
            raise
