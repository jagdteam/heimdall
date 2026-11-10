"""The server's connection to the broker: receives every node's readings.

Step 3 only receives and hands each reading on. Checking signatures is step 4
and saving to InfluxDB is step 5 (README.md, order of work).
"""

import logging
import ssl
from collections.abc import Callable

import paho.mqtt.client as mqtt
from paho.mqtt.reasoncodes import ReasonCode

from heimdall_server.settings import Settings

# Every node's readings (docs/data-schema.md); + matches any one node id.
READING_TOPIC = "heimdall/v1/node/+/reading"

# A fixed client id. With clean session off, the broker keeps this id's
# subscription and queues readings for it while the server is down, then
# delivers them when it reconnects. Run one server per broker: a second one
# with the same id would push the first off.
CLIENT_ID = "heimdall-server"

log = logging.getLogger(__name__)


def printable(payload: bytes) -> str:
    """Returns bytes as text that is safe to print to a terminal: printable
    ASCII as is, and every other byte as \\xNN. Messages come from the network,
    so one must never reach the terminal as a control sequence that could
    clear or rewrite the screen. A signed reading is plain ASCII, so it prints unchanged."""
    return "".join(chr(byte) if 0x20 <= byte <= 0x7E else f"\\x{byte:02x}" for byte in payload)


class LoginRefusedError(RuntimeError):
    """The broker refused the server's login or its subscription."""


class ReadingSubscriber:
    """The server's MQTT client: logs in over TLS, subscribes to every node's
    readings at QoS 1 with a persistent session, and passes each reading's
    topic and payload to on_reading."""

    def __init__(self, settings: Settings, on_reading: Callable[[str, bytes], None]) -> None:
        """Prepares the client; nothing connects until run()."""
        self._settings = settings
        self._on_reading = on_reading
        self._refusal: str | None = None
        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=CLIENT_ID,
            clean_session=False,
            protocol=mqtt.MQTTv311,
        )
        # PROTOCOL_TLS_CLIENT checks that the CA signed the broker's
        # certificate and that the certificate names the host connected to.
        self._client.tls_set(ca_certs=str(settings.ca_file), tls_version=ssl.PROTOCOL_TLS_CLIENT)
        self._client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
        self._client.on_connect = self._handle_connect
        self._client.on_subscribe = self._handle_subscribe
        self._client.on_message = self._handle_message
        self._client.on_disconnect = self._handle_disconnect

    def run(self) -> None:
        """Connects and hands on readings until stop() is called. After a lost
        connection the client reconnects by itself and the broker delivers what
        it queued meanwhile.

        Raises LoginRefusedError when the broker refuses the login or the
        subscription, ssl.SSLCertVerificationError when the broker's certificate
        does not check out against the CA, and OSError when the broker cannot be
        reached at the start."""
        self._client.connect(self._settings.mqtt_host, self._settings.mqtt_port)
        self._client.loop_forever(retry_first_connection=False)
        if self._refusal is not None:
            raise LoginRefusedError(self._refusal)

    def stop(self) -> None:
        """Disconnects cleanly, so run() returns."""
        self._client.disconnect()

    def _handle_connect(self, client, userdata, flags, reason_code: ReasonCode, properties) -> None:
        """Subscribes after each successful login, including after a reconnect.
        A refused login stops the client, rather than retrying a password that
        will never work."""
        if reason_code.is_failure:
            self._refusal = (
                f"broker refused the login as {self._settings.mqtt_username}: {reason_code}"
            )
            client.disconnect()
            return
        log.info("connected to %s:%d", self._settings.mqtt_host, self._settings.mqtt_port)
        client.subscribe(READING_TOPIC, qos=1)

    def _handle_subscribe(self, client, userdata, mid, reason_codes: list, properties) -> None:
        """Logs the subscription, or stops when the broker's access rules refuse it."""
        if reason_codes[0].is_failure:
            self._refusal = f"broker refused the subscription to {READING_TOPIC}: {reason_codes[0]}"
            client.disconnect()
            return
        log.info("subscribed to %s", READING_TOPIC)

    def _handle_message(self, client, userdata, message: mqtt.MQTTMessage) -> None:
        """Hands one received reading on, as its topic and its raw payload bytes."""
        self._on_reading(message.topic, message.payload)

    def _handle_disconnect(self, client, userdata, flags, reason_code: ReasonCode, properties):
        """Logs a lost connection; the client then reconnects by itself."""
        if reason_code.is_failure:
            log.warning("lost the broker (%s); reconnecting", reason_code)
