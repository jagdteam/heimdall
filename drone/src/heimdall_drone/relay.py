"""Gjallarhorn's video relay: the Tello's raw H.264, which only Gjallarhorn
receives from the drone, sent on to a local UDP port for the vision code."""

import logging
import queue
import socket
import threading
import time
from collections.abc import Iterator
from types import TracebackType

from heimdall_drone.frames import Frame, H264Frames

log = logging.getLogger(__name__)

# The Tello's own state and video ports. Only Gjallarhorn may open them
# (CLAUDE.md), so the reader refuses them even by mistake.
TELLO_PORTS = (8890, 11111)
# Ports below 1024 need root, and nothing here should; 65535 is the highest there is.
LOWEST_PORT, HIGHEST_PORT = 1024, 65535
# A UDP datagram is at most this many bytes.
MAX_DATAGRAM = 65535
# A big receive buffer, as Gjallarhorn uses, so a burst of video is not dropped
# before the receiver thread takes it.
RECEIVE_BUFFER = 1 << 20
# How often the receiver thread checks whether the reader was closed.
POLL_S = 0.1


def check_port(port: int) -> int:
    """Returns port if the reader may listen on it, and raises ValueError
    otherwise: outside 1024 to 65535, or one of the Tello's own ports."""
    if port in TELLO_PORTS:
        raise ValueError(
            f"port {port} is the Tello's own; only Gjallarhorn opens it, so read its relay port"
        )
    if not LOWEST_PORT <= port <= HIGHEST_PORT:
        raise ValueError(f"port {port} is outside {LOWEST_PORT} to {HIGHEST_PORT}")
    return port


class RelayReader:
    """Listens on one UDP port on this machine (127.0.0.1 only, since the
    relay and the vision code share a laptop) and decodes the H.264 relayed
    there into frames, each timed by when its last byte arrived. A thread of
    its own takes each datagram off the port the moment it arrives and stamps
    it, so a frame's time stays right however slowly frames are read. It reads
    one stream; make a new reader for the next."""

    def __init__(self, port: int) -> None:
        """Opens the port and starts receiving, or raises ValueError for a
        port it may not use and OSError when another program holds it."""
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RECEIVE_BUFFER)
            self._socket.bind(("127.0.0.1", check_port(port)))
        except (ValueError, OSError):
            self._socket.close()
            raise
        self._socket.settimeout(POLL_S)
        self.address: tuple[str, int] = self._socket.getsockname()
        self.decoder = H264Frames()
        # Datagrams decoded so far.
        self.datagrams = 0
        # (datagram, arrival time) in order, or the OSError that stopped the receiver.
        self._arrivals: queue.Queue[tuple[bytes, float] | OSError] = queue.Queue()
        self._closing = threading.Event()
        self._read = False
        self._receiver = threading.Thread(target=self._receive, name="relay", daemon=True)
        self._receiver.start()

    def frames(self, idle_s: float, first_wait_s: float | None = None) -> Iterator[Frame]:
        """Yields each frame as it completes. Waits up to first_wait_s seconds
        for the relay to start (None: until it does), so the reader can be
        started first. Ends, with the last frame, once nothing has arrived for
        idle_s seconds after that: the relay has stopped. Raises RuntimeError
        on a second call, and the receiver's OSError if the port failed."""
        if self._read:
            raise RuntimeError("a RelayReader reads one stream; make a new one for the next")
        self._read = True
        wait = first_wait_s
        while True:
            try:
                arrival = self._arrivals.get(timeout=wait)
            except queue.Empty:
                break
            if isinstance(arrival, OSError):
                raise arrival
            data, arrived_s = arrival
            wait = idle_s
            self.datagrams += 1
            yield from self.decoder.feed(data, arrived_s)
        yield from self.decoder.flush()

    def _receive(self) -> None:
        """Runs on the receiver thread until the reader is closed: takes each
        datagram off the port, stamps it with the wall clock, and queues it.
        An error on the port is logged and handed to frames() to raise."""
        while not self._closing.is_set():
            try:
                data = self._socket.recv(MAX_DATAGRAM)
            except TimeoutError:
                continue
            except OSError as error:
                if not self._closing.is_set():
                    log.error("the relay port %d stopped receiving: %s", self.address[1], error)
                    self._arrivals.put(error)
                return
            self._arrivals.put((data, time.time()))

    def close(self) -> None:
        """Stops the receiver thread and closes the port."""
        self._closing.set()
        self._receiver.join()
        self._socket.close()

    def __enter__(self) -> "RelayReader":
        """Lets the reader be used in a with block, which closes the port."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Closes the port at the end of the with block."""
        self.close()
