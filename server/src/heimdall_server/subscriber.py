"""The server's connection to the broker: receives every node's readings,
hands each one on, as its topic and raw payload, to be checked (handling.py),
and publishes the signed ack it gets back.
"""

import logging
import ssl
import sys
import time
from collections.abc import Callable

import paho.mqtt.client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode

from heimdall_server.settings import MQTT_USERNAME, Settings

# Every node's readings (docs/data-schema.md); + matches any one node id.
READING_TOPIC = "heimdall/v1/node/+/reading"

# A fixed client id. With a persistent session, the broker keeps this id's
# subscription and queues readings for it while the server is down, then
# delivers them when it reconnects. Only one server may run per broker: a
# second one with the same id takes the session over, and the first stops.
CLIENT_ID = "heimdall-server"

# How long the broker keeps the session of a server that is down: the MQTT 5
# maximum, which Mosquitto reads as "never expires".
SESSION_NEVER_EXPIRES = 0xFFFFFFFF

# The MQTT 5 reason the broker gives a client it disconnects because another
# client logged in with the same client id.
SESSION_TAKEN_OVER = ReasonCode(PacketTypes.DISCONNECT, "Session taken over")

# How often run() checks whether to stop, in seconds.
POLL_SECONDS = 0.2

# How often run() calls on_tick, in seconds: the server sets each node's
# state every 5 s (docs/data-schema.md, Node state).
TICK_SECONDS = 5.0

# What on_reading returns: the topic and message of the ack to publish, or None.
Ack = tuple[str, str] | None

log = logging.getLogger(__name__)


def printable(payload: bytes) -> str:
    """Returns bytes as text that is safe to print to a terminal: printable
    ASCII as is, and every other byte as \\xNN. Messages come from the network,
    so one must never reach the terminal as a control sequence that could
    clear or rewrite the screen. A signed reading is plain ASCII, so it prints unchanged."""
    return "".join(chr(byte) if 0x20 <= byte <= 0x7E else f"\\x{byte:02x}" for byte in payload)


class LoginRefusedError(RuntimeError):
    """The broker refused the server's login or its subscription."""


class BrokerUnreachableError(RuntimeError):
    """The broker could not be reached when the server started."""


class AnotherServerError(RuntimeError):
    """Another server logged in with the same client id and took the session over."""


class ReadingHandlerError(RuntimeError):
    """Handing a reading on failed, such as printing it to a closed pipe."""


class ReadingSubscriber:
    """The server's MQTT client: logs in over TLS, subscribes to every node's
    readings at QoS 1 with a persistent session, passes each reading's topic
    and payload to on_reading, publishes the ack it returns at QoS 0 (the
    schema's ack is QoS 0, not retained), and calls on_tick every 5 s."""

    def __init__(
        self,
        settings: Settings,
        on_reading: Callable[[str, bytes], Ack],
        on_tick: Callable[[], object] = lambda: None,
    ) -> None:
        """Prepares the client; nothing connects until run(). Raises
        ssl.SSLError when the CA file holds no certificate."""
        self._settings = settings
        self._on_reading = on_reading
        self._on_tick = on_tick
        self._stop_requested = False
        self._fatal: Exception | None = None
        # MQTT 5, so the broker says why it drops the server, such as another
        # server taking the session over, where MQTT 3.1.1 only closes the connection.
        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=CLIENT_ID,
            protocol=mqtt.MQTTv5,
        )
        # PROTOCOL_TLS_CLIENT checks that the CA signed the broker's
        # certificate and that the certificate names the host connected to.
        self._client.tls_set(ca_certs=str(settings.ca_file), tls_version=ssl.PROTOCOL_TLS_CLIENT)
        self._client.username_pw_set(MQTT_USERNAME, settings.mqtt_password)
        self._client.on_connect = self._handle_connect
        self._client.on_connect_fail = self._handle_connect_fail
        self._client.on_subscribe = self._handle_subscribe
        self._client.on_message = self._handle_message
        self._client.on_disconnect = self._handle_disconnect

    def run(self) -> None:
        """Connects and hands on readings until request_stop() is called.
        After a lost connection the client reconnects by itself, logging each
        failed attempt, and the broker delivers what it queued meanwhile.

        Raises ssl.SSLCertVerificationError when the broker's certificate does
        not check out against the CA, at the start or on a reconnect;
        BrokerUnreachableError when the broker cannot be reached at the start;
        LoginRefusedError when the broker refuses the login or the
        subscription; AnotherServerError when another server takes the session
        over; and ReadingHandlerError when on_reading fails."""
        session = Properties(PacketTypes.CONNECT)
        session.SessionExpiryInterval = SESSION_NEVER_EXPIRES
        try:
            self._client.connect(
                self._settings.mqtt_host,
                self._settings.mqtt_port,
                clean_start=False,
                properties=session,
            )
        except ssl.SSLCertVerificationError:
            raise
        except OSError as error:
            raise BrokerUnreachableError(
                f"cannot reach the broker at {self._settings.mqtt_host}:"
                f"{self._settings.mqtt_port}: {error}"
            ) from error
        # paho's own thread runs the connection, so this thread only checks
        # two flags, and a signal handler can stop the server by setting one.
        self._client.loop_start()
        next_tick = time.monotonic()
        try:
            while not self._stop_requested and self._fatal is None:
                if time.monotonic() >= next_tick:
                    self._on_tick()
                    next_tick += TICK_SECONDS
                time.sleep(POLL_SECONDS)
        finally:
            self._client.disconnect()
            self._client.loop_stop()
        if self._fatal is not None:
            raise self._fatal

    def request_stop(self) -> None:
        """Asks run() to disconnect cleanly and return. It only sets a flag, so
        it is safe to call from a signal handler."""
        self._stop_requested = True

    def _fail(self, error: Exception) -> None:
        """Records why the server must stop; run() raises it."""
        if self._fatal is None:
            self._fatal = error

    def _handle_connect(self, client, userdata, flags, reason_code: ReasonCode, properties) -> None:
        """Subscribes after each successful login, including after a reconnect.
        A refused login stops the server, rather than retrying a password that
        will never work."""
        if reason_code.is_failure:
            refusal = f"broker refused the login as {MQTT_USERNAME}: {reason_code}"
            self._fail(LoginRefusedError(refusal))
            return
        log.info("connected to %s:%d", self._settings.mqtt_host, self._settings.mqtt_port)
        client.subscribe(READING_TOPIC, qos=1)

    def _handle_connect_fail(self, client, userdata) -> None:
        """Logs one failed reconnect. paho calls this while handling the error,
        so sys.exc_info() holds it. A certificate that no longer checks out
        stops the server: retrying cannot fix it, and readings would pile up unseen."""
        error = sys.exc_info()[1]
        if isinstance(error, ssl.SSLCertVerificationError):
            self._fail(error)
            return
        log.warning("reconnecting to the broker failed (%s); trying again", error)

    def _handle_subscribe(self, client, userdata, mid, reason_codes: list, properties) -> None:
        """Logs the subscription, or stops when the broker's access rules refuse it."""
        if reason_codes[0].is_failure:
            self._fail(
                LoginRefusedError(
                    f"broker refused the subscription to {READING_TOPIC}: {reason_codes[0]}"
                )
            )
            return
        log.info("subscribed to %s", READING_TOPIC)

    def _handle_message(self, client, userdata, message: mqtt.MQTTMessage) -> None:
        """Hands one received reading on, as its topic and its raw payload
        bytes, and publishes the ack it returns. A failure there stops the
        server and is reported as itself."""
        try:
            ack = self._on_reading(message.topic, message.payload)
        except Exception as error:
            self._fail(ReadingHandlerError(f"could not handle a reading: {error!r}"))
            return
        if ack is not None:
            self._publish_ack(*ack)

    def _publish_ack(self, topic: str, message: str) -> None:
        """Publishes one ack at QoS 0, not retained. A lost ack only delays
        REF OK until the next reading's, so a failure is logged, not fatal."""
        info = self._client.publish(topic, message, qos=0, retain=False)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            log.warning("could not publish the ack on %s: %s", topic, mqtt.error_string(info.rc))

    def _handle_disconnect(self, client, userdata, flags, reason_code: ReasonCode, properties):
        """Logs a lost connection; the client then reconnects by itself. When
        another server took the session over, this one stops instead: the two
        would push each other off forever and split the readings between them."""
        if reason_code == SESSION_TAKEN_OVER:
            self._fail(
                AnotherServerError(
                    f"another server logged in as {MQTT_USERNAME} with client id "
                    f"{CLIENT_ID} and took over; run only one server per broker"
                )
            )
        elif reason_code.is_failure:
            log.warning("lost the broker (%s); reconnecting", reason_code)
