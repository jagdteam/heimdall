"""The server's connection to the broker: receives every node's readings and
hands them on one at a time, in the order they came. Each one is confirmed to
the broker only once it has been handled, so a reading the server could not
store is never lost: the broker keeps it and sends it again (decision 0016 in
the team brain).
"""

import logging
import queue
import ssl
import sys
import threading
import time
from collections import deque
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

# How many readings the broker may send before the server confirms one. The
# rest wait at the broker, so a server stuck on a down InfluxDB holds only
# this many in memory.
RECEIVE_MAXIMUM = 20

# How many handled readings the worker remembers, to know a copy the broker
# sends again after a reconnect. The broker sends again only what it had sent
# and not seen confirmed, at most RECEIVE_MAXIMUM, so twice that is plenty.
HANDLED_REMEMBERED = 2 * RECEIVE_MAXIMUM

# How long a stopping server waits for the reading in hand, in seconds. One
# InfluxDB call can take 10 s (store.TIMEOUT_MS), and a node's first reading
# needs two. A reading still in hand after this is left unconfirmed, for the
# broker to send again.
WORKER_STOP_SECONDS = 15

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


class NotStored(Exception):  # noqa: N818 - it names what happened, as StopIteration does
    """Raised by on_reading when the server stops before the reading could be
    stored. The reading is left unconfirmed, so the broker sends it again
    after the restart. Raised while the server is not stopping, it stops the
    server as a ReadingHandlerError."""


class ReadingSubscriber:
    """The server's MQTT client: logs in over TLS, subscribes to every node's
    readings at QoS 1 with a persistent session, and passes each reading's
    topic and payload to on_reading, one at a time in arrival order, on a
    thread of its own. A reading is confirmed to the broker only once
    on_reading returns, and only on the connection it came on. subscribed is
    set each time the broker takes the subscription, and stopping once the
    server starts to stop."""

    def __init__(
        self,
        settings: Settings,
        on_reading: Callable[[str, bytes], None],
        stopping: threading.Event | None = None,
    ) -> None:
        """Prepares the client; nothing connects until run(). stopping, when
        given, is the event to set as the server starts to stop, shared with
        whatever on_reading waits on. Raises ssl.SSLError when the CA file
        holds no certificate."""
        self._settings = settings
        self._on_reading = on_reading
        self._stop_requested = False
        self._fatal: Exception | None = None
        self.subscribed = threading.Event()
        self.stopping = stopping or threading.Event()
        # Each received reading waits here with the number of the connection
        # it came on, counted up at each login.
        self._inbox: queue.Queue[tuple[int, mqtt.MQTTMessage] | None] = queue.Queue()
        self._worker = threading.Thread(target=self._work, name="readings", daemon=True)
        self._handled: deque[bytes] = deque(maxlen=HANDLED_REMEMBERED)
        # Guards the connection number and whether it is up, so a confirmation
        # is never sent while the connection is being replaced.
        self._ack_lock = threading.Lock()
        self._connection = 0
        self._connected = False
        # MQTT 5, so the broker says why it drops the server, such as another
        # server taking the session over, where MQTT 3.1.1 only closes the connection.
        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=CLIENT_ID,
            protocol=mqtt.MQTTv5,
            # The worker confirms each reading once it is handled, not paho on arrival.
            manual_ack=True,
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
        session.ReceiveMaximum = RECEIVE_MAXIMUM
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
        # paho's own thread runs the connection and the worker handles the
        # readings, so this thread only checks two flags, and a signal handler
        # can stop the server by setting one.
        self._worker.start()
        self._client.loop_start()
        try:
            while not self._stop_requested and self._fatal is None:
                time.sleep(POLL_SECONDS)
        finally:
            self._stop_worker()
            self._client.disconnect()
            self._client.loop_stop()
        if self._fatal is not None:
            raise self._fatal

    def request_stop(self) -> None:
        """Asks run() to disconnect cleanly and return. It only sets a flag, so
        it is safe to call from a signal handler."""
        self._stop_requested = True

    def _stop_worker(self) -> None:
        """Lets the worker finish the reading in hand, then stops it. Readings
        still waiting are left unconfirmed, for the broker to send again."""
        self.stopping.set()
        self._inbox.put(None)
        self._worker.join(WORKER_STOP_SECONDS)
        if self._worker.is_alive():
            log.warning("stopped with a reading still being handled; the broker sends it again")

    def _work(self) -> None:
        """Hands on each received reading in arrival order and confirms it to
        the broker once on_reading returns. A copy the broker sends again of a
        reading already handled, after a reconnect, is confirmed without being
        handed on again, so the checks never see an older reading after a
        newer one and drop it as a replay. Stops when the server stops, or at
        the first failure, which stops the server as that error."""
        while True:
            item = self._inbox.get()
            if item is None or self.stopping.is_set():
                return
            connection, message = item
            try:
                # DUP is set by the broker only when it sends a message again,
                # never passed on from whoever published it.
                if message.dup and message.payload in self._handled:
                    log.info("the broker sent a handled reading again on %s", message.topic)
                else:
                    self._on_reading(message.topic, message.payload)
                    self._handled.append(message.payload)
                self._confirm(connection, message)
            except NotStored:
                if not self.stopping.is_set():
                    self._fail(ReadingHandlerError("gave up on a reading while not stopping"))
                return
            except Exception as error:
                self._fail(ReadingHandlerError(f"could not handle a reading: {error!r}"))
                return

    def _confirm(self, connection: int, message: mqtt.MQTTMessage) -> None:
        """Confirms one handled reading to the broker, but only while the
        connection it came on is still up. A message number means something
        only on its own connection: after a reconnect the broker may give the
        same number to a newer reading, and confirming that one before it is
        handled would lose it. A reading left unconfirmed this way is sent
        again, and then confirmed as a copy."""
        with self._ack_lock:
            if connection == self._connection and self._connected:
                self._client.ack(message.mid, message.qos)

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
        with self._ack_lock:
            self._connection += 1
            self._connected = True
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
        self.subscribed.set()

    def _handle_message(self, client, userdata, message: mqtt.MQTTMessage) -> None:
        """Queues one received reading for the worker, with the connection it
        came on, so paho's thread never waits on InfluxDB and keeps the
        connection alive meanwhile."""
        self._inbox.put((self._connection, message))

    def _handle_disconnect(self, client, userdata, flags, reason_code: ReasonCode, properties):
        """Logs a lost connection; the client then reconnects by itself. When
        another server took the session over, this one stops instead: the two
        would push each other off forever and split the readings between them."""
        with self._ack_lock:
            self._connected = False
        if reason_code == SESSION_TAKEN_OVER:
            # Stops paho logging in again while run() waits for the worker,
            # which would take the session back from the other server.
            client.disconnect()
            self._fail(
                AnotherServerError(
                    f"another server logged in as {MQTT_USERNAME} with client id "
                    f"{CLIENT_ID} and took over; run only one server per broker"
                )
            )
        elif reason_code.is_failure:
            log.warning("lost the broker (%s); reconnecting", reason_code)
