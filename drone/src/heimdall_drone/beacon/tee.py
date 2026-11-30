"""python -m heimdall_drone.beacon.tee: shares Gjallarhorn's video relay. Only
one program can listen on the relay's port, so this one does, and passes every
datagram on unchanged to each listener: giuseppi's SLAM and the beacon finder.
It never opens or sends to the Tello's own ports."""

import argparse
import logging
import socket
import sys
import threading

from heimdall_drone.relay import MAX_DATAGRAM, POLL_S, RECEIVE_BUFFER, check_port

log = logging.getLogger("heimdall_drone.beacon.tee")

# Where Gjallarhorn's relay sends the raw video, and where it is passed on to.
LISTEN_PORT = 11112
SLAM_PORT = 11116
FINDER_PORT = 11117


class Tee:
    """Listens on one local UDP port and sends a copy of each datagram to
    every out port on this machine, in the order they arrived. A listener that
    is not running yet only loses its own copies."""

    def __init__(self, listen_port: int, out_ports: list[int]) -> None:
        """Opens the listening port, or raises ValueError for a port it may not
        use (or an out port that is its own) and OSError when another program
        holds it."""
        for port in [listen_port, *out_ports]:
            check_port(port)
        if listen_port in out_ports:
            raise ValueError(f"port {listen_port} is both listened on and forwarded to")
        self._outs = [("127.0.0.1", port) for port in out_ports]
        self._in = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._in.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RECEIVE_BUFFER)
            self._in.bind(("127.0.0.1", listen_port))
        except OSError:
            self._in.close()
            raise
        self._in.settimeout(POLL_S)
        # Sending from a socket of its own keeps a missing listener's error
        # (Windows reports it on the next call) off the listening socket.
        self._out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.address: tuple[str, int] = self._in.getsockname()
        self._closing = threading.Event()
        # Datagrams received, and copies that could not be sent, per out port.
        self.forwarded = 0
        self.failed = dict.fromkeys(out_ports, 0)

    def run(self) -> None:
        """Passes datagrams on until close() is called. A copy that cannot be
        sent (its listener is not running) is counted, and the first for each
        port is logged; the others still go out."""
        while not self._closing.is_set():
            try:
                data = self._in.recv(MAX_DATAGRAM)
            except TimeoutError:
                continue
            except OSError as error:
                if self._closing.is_set():
                    return
                log.error("the relay port %d stopped receiving: %s", self.address[1], error)
                raise
            self.forwarded += 1
            for out in self._outs:
                self._send(data, out)

    def _send(self, data: bytes, out: tuple[str, int]) -> None:
        """Sends one copy to out, counting (and the first time logging) a failure."""
        try:
            self._out.sendto(data, out)
        except OSError as error:
            if not self.failed[out[1]]:
                log.warning("cannot pass video on to port %d (not running?): %s", out[1], error)
            self.failed[out[1]] += 1

    def close(self) -> None:
        """Stops run() within POLL_S and closes both sockets."""
        self._closing.set()
        self._in.close()
        self._out.close()


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line; argparse exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone.beacon.tee",
        description="Listen on Gjallarhorn's video relay port and pass every datagram on "
        "unchanged to SLAM and to the beacon finder.",
    )
    parser.add_argument("--listen-port", type=int, default=LISTEN_PORT, help="the relay's port")
    parser.add_argument("--slam-port", type=int, default=SLAM_PORT, help="SLAM's port")
    parser.add_argument("--finder-port", type=int, default=FINDER_PORT, help="the finder's port")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Runs the tee until Ctrl-C. Returns 2 for a port it may not use and 1
    when the listening port is taken."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    try:
        tee = Tee(args.listen_port, [args.slam_port, args.finder_port])
    except ValueError as error:
        log.error("%s", error)
        return 2
    except OSError as error:
        log.error("cannot listen on port %d: %s", args.listen_port, error)
        return 1
    log.info(
        "passing 127.0.0.1:%d on to :%d and :%d",
        args.listen_port,
        args.slam_port,
        args.finder_port,
    )
    try:
        tee.run()
    except KeyboardInterrupt:
        pass
    finally:
        tee.close()
    log.info("stopped: %d datagrams passed on, failed copies %s", tee.forwarded, tee.failed)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
