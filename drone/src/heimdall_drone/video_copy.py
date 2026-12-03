"""Copies Gjallarhorn's video relay to more than one local port, so two
readers (SLAM and the LED finder, say) can share one drone video. Gjallarhorn
relays to one port only, and only one program can read a UDP port.

    python -m heimdall_drone.video_copy --listen 11112 --to 11116 --to 11117

Each datagram goes on unchanged, in the order it came, to every --to port on
this machine. Nothing listening on a --to port is fine: that copy is dropped.
It never opens the Tello's own ports (CLAUDE.md)."""

import argparse
import logging
import socket
import sys
import threading
from types import TracebackType

from heimdall_drone.relay import MAX_DATAGRAM, POLL_S, RECEIVE_BUFFER, check_port

log = logging.getLogger(__name__)

# How often the command line logs how much it has copied.
REPORT_S = 10.0


def ignore_port_unreachable(sock: socket.socket) -> None:
    """On Windows, a datagram sent to a port nobody reads makes a later call on
    the socket fail with ConnectionResetError (WSAECONNRESET). A copy port with
    no reader is normal here, so turn that report off. Other systems never
    raise it for UDP, so this does nothing there."""
    if sys.platform == "win32":
        sock.ioctl(socket.SIO_UDP_CONNRESET, False)


class VideoCopy:
    """Listens on one UDP port on this machine and sends each datagram, as
    is, to every copy port, on a thread of its own until closed."""

    def __init__(self, listen: int, copies: list[int]) -> None:
        """Opens the port and starts copying, or raises ValueError for a port
        it may not use and OSError when another program holds the port."""
        if not copies:
            raise ValueError("give at least one port to copy to")
        check_port(listen)
        for port in copies:
            check_port(port)
            if port == listen:
                raise ValueError(f"port {port} is the one it listens on, so it would loop")
        self.copies = list(dict.fromkeys(copies))
        # Datagrams received, and copies that could not be sent.
        self.received = 0
        self.send_errors = 0
        self._in = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            ignore_port_unreachable(self._in)
            ignore_port_unreachable(self._out)
            self._in.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RECEIVE_BUFFER)
            self._in.bind(("127.0.0.1", listen))
        except OSError:
            self.close_sockets()
            raise
        self._in.settimeout(POLL_S)
        self.listen = listen
        self._closing = threading.Event()
        self._thread = threading.Thread(target=self._run, name="video-copy", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        """Takes each datagram off the port and sends it to every copy port.
        A failed send (no reader there, on some systems) is counted, not fatal."""
        while not self._closing.is_set():
            try:
                data = self._in.recv(MAX_DATAGRAM)
            except (TimeoutError, ConnectionResetError):
                # ConnectionResetError: Windows reporting that an earlier copy
                # found no reader. Harmless; keep copying.
                continue
            except OSError as error:
                if not self._closing.is_set():
                    log.error("port %d stopped receiving: %s", self.listen, error)
                return
            self.received += 1
            for port in self.copies:
                try:
                    self._out.sendto(data, ("127.0.0.1", port))
                except OSError:
                    self.send_errors += 1

    def close_sockets(self) -> None:
        """Closes both sockets."""
        self._in.close()
        self._out.close()

    def close(self) -> None:
        """Stops copying and closes the port."""
        self._closing.set()
        self._thread.join()
        self.close_sockets()

    def __enter__(self) -> "VideoCopy":
        """Lets the copy be used in a with block, which closes it."""
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Closes the copy at the end of the with block."""
        self.close()


def main(argv: list[str] | None = None, stop: threading.Event | None = None) -> int:
    """Copies until Ctrl-C (or until stop is set, for tests). Returns 0, or 2
    for a port it may not use and 1 when the port is taken."""
    logging.basicConfig(level=logging.INFO, format="video_copy: %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="python -m heimdall_drone.video_copy")
    parser.add_argument("--listen", type=int, default=11112, help="Gjallarhorn's relay port")
    parser.add_argument("--to", type=int, action="append", required=True, help="a copy port")
    args = parser.parse_args(argv)
    try:
        copy = VideoCopy(args.listen, args.to)
    except ValueError as error:
        print(f"video_copy: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"video_copy: cannot listen on {args.listen}: {error}", file=sys.stderr)
        return 1
    stop = stop or threading.Event()
    ports = ", ".join(str(port) for port in copy.copies)
    log.info("copying 127.0.0.1:%d to %s", args.listen, ports)
    with copy:
        try:
            while not stop.wait(REPORT_S):
                log.info("%d datagrams copied, %d sends failed", copy.received, copy.send_errors)
        except KeyboardInterrupt:
            pass
    log.info("stopped: %d datagrams copied, %d sends failed", copy.received, copy.send_errors)
    return 0


if __name__ == "__main__":
    sys.exit(main())
