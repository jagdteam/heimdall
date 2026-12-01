"""python -m heimdall_drone.beacon.live: the live beacon finder (HMDL-93). Reads
the Tello's video from the tee's copy of Gjallarhorn's relay, finds the node's
blinking LEDs, and sends where they are in each measured frame to Gjallarhorn
as one signed UDP datagram on this machine, in the drift tracker's envelope
plus ds (how big the board looks, in pixels). It sends the drone nothing."""

import argparse
import logging
import os
import socket
import sys
import threading
import time
from collections.abc import Callable

from heimdall_drone.beacon.finder import BeaconFinder
from heimdall_drone.beacon.picture import look
from heimdall_drone.drift.live import NewestFrame, Recorder
from heimdall_drone.drift.tracker_message import (
    TrackerKeyError,
    load_key,
    sign_datagram,
    write_body,
)
from heimdall_drone.frames import Frame
from heimdall_drone.relay import RelayReader, check_port

log = logging.getLogger("heimdall_drone.beacon.live")

# The tee's copy of the relay, and where Gjallarhorn's Home mode listens.
RELAY_PORT = 11117
GJ_PORT = 11114
# Wait for the relay to start for as long as it takes, and count the stream
# as ended after this many seconds with nothing arriving.
FIRST_WAIT_S = None
IDLE_S = 5.0


class BeaconTracker:
    """Turns frames into signed datagrams, numbered from 0: each frame's
    beacon offset from the picture centre (dx, dy, + right, + down) and the
    board's size (ds), all in full-frame pixels, with ok false (dx, dy 0, ds 1.0)
    when no beacon is seen."""

    def __init__(self, key: bytes, clock: Callable[[], float] = time.time) -> None:
        """Starts at message 0 with no frames seen. clock gives the send time in
        seconds since 1970; it is a parameter so tests can fix it."""
        self._key = key
        self._clock = clock
        self._finder = BeaconFinder()
        self._seq = 0

    def datagram_for(self, frame: Frame) -> bytes:
        """The signed datagram for this frame; ts is the frame's arrival time in ms."""
        beacon = look(self._finder, frame).full
        body = write_body(
            self._seq,
            round(frame.time_s * 1000),
            round(self._clock() * 1000),
            round(beacon.dx, 3),
            round(beacon.dy, 3),
            beacon.ok,
            round(beacon.ds, 3),
        )
        self._seq += 1
        return sign_datagram(body, self._key)


def run(key: bytes, relay_port: int, gj_port: int, record: Recorder | None = None) -> int:
    """Listens on relay_port and sends a datagram per measured frame to
    gj_port until the relay stops for IDLE_S seconds or Ctrl-C. Frames are
    decoded on a thread of their own and the finder always takes the newest,
    skipping any it is behind on. Each message sent is then written to record,
    if given. Returns 0."""
    tracker = BeaconTracker(key)
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    newest = NewestFrame()
    sent = failed = 0
    problem: list[OSError] = []
    try:
        with RelayReader(relay_port) as reader:
            log.info("waiting for video on 127.0.0.1:%d, sending to :%d", relay_port, gj_port)

            def decode() -> None:
                """Hands each decoded frame to the finder, then closes the mailbox."""
                try:
                    for frame in reader.frames(IDLE_S, FIRST_WAIT_S):
                        newest.put(frame)
                except OSError as error:
                    problem.append(error)
                finally:
                    newest.close()

            threading.Thread(target=decode, name="decode", daemon=True).start()
            while (frame := newest.get()) is not None:
                datagram = tracker.datagram_for(frame)
                try:
                    out.sendto(datagram, ("127.0.0.1", gj_port))
                except OSError as error:
                    if not failed:
                        log.warning("a datagram to port %d failed: %s", gj_port, error)
                    failed += 1
                else:
                    sent += 1
                    if record:  # after the send, so recording never delays it
                        record.write(datagram)
    except KeyboardInterrupt:
        pass
    finally:
        out.close()
    log.info(
        "stopped: %d messages sent, %d failed, %d frames skipped", sent, failed, newest.skipped
    )
    if problem:
        raise problem[0]
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line; argparse exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone.beacon.live",
        description="Find the node's blinking LEDs in the Tello's video and send where they "
        "are to Gjallarhorn as a signed UDP datagram per frame. The key is read from the "
        "environment variable HEIMDALL_TRACKER_KEY.",
    )
    parser.add_argument("--relay-port", type=int, default=RELAY_PORT, help="the tee's copy")
    parser.add_argument("--gj-port", type=int, default=GJ_PORT, help="where Gjallarhorn listens")
    parser.add_argument("--record", help="save every message sent as a row of this CSV file")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Starts the finder. Returns 2, with the reason on stderr, when the key,
    a port or the record file cannot be used."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    try:
        key = load_key(os.environ)
        check_port(args.relay_port)
        check_port(args.gj_port)
        if args.relay_port == args.gj_port:
            raise ValueError(f"the relay port and the Gjallarhorn port are both {args.gj_port}")
    except (TrackerKeyError, ValueError) as error:
        log.error("%s", error)
        return 2
    try:
        record = Recorder(args.record) if args.record else None
    except OSError as error:
        log.error("cannot open the record file %s: %s", args.record, error)
        return 2
    try:
        return run(key, args.relay_port, args.gj_port, record)
    except OSError as error:
        log.error("cannot listen on port %d: %s", args.relay_port, error)
        return 1
    finally:
        if record:
            record.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
