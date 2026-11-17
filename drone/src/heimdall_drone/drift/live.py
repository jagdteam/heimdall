"""python -m heimdall_drone.drift.live: the live drift tracker (drift-hold plan,
step C3). Reads the Tello's video from Gjallarhorn's relay, measures how far
the picture moved since the previous frame, and sends each frame's shift to
Gjallarhorn as one signed UDP datagram on this machine. It only sends
measurements; it sends the drone nothing."""

import argparse
import logging
import os
import socket
import sys
import time
from collections.abc import Callable

import cv2

from heimdall_drone.drift.picture_shift import PictureShift
from heimdall_drone.drift.tracker_message import (
    TrackerKeyError,
    load_key,
    sign_datagram,
    write_body,
)
from heimdall_drone.frames import Frame
from heimdall_drone.relay import RelayReader, check_port

log = logging.getLogger("heimdall_drone.drift.live")

RELAY_PORT = 11112
GJ_PORT = 11113
# The frame is measured at this fraction of its size, which is faster than full
# size (about 21 frames a second; the Tello sends 30), and the shift is scaled
# back up to full-frame pixels. Not 0.5: on flight-20261116-145134 half size
# under-read big slides by up to 33%.
SCALE = 0.75
# Seconds to wait for the relay to start, and with nothing arriving before
# the stream counts as ended.
FIRST_WAIT_S = None
IDLE_S = 5.0


class LiveTracker:
    """Turns frames into signed datagrams: each frame's shift since the one
    before, in full-frame pixels, numbered from 0."""

    def __init__(self, key: bytes, clock: Callable[[], float] = time.time) -> None:
        """Starts at message 0 with no frame seen. clock gives the send time in
        seconds since 1970; it is a parameter so tests can fix it."""
        self._key = key
        self._clock = clock
        self._picture = PictureShift()
        self._seq = 0

    def datagram_for(self, frame: Frame) -> bytes:
        """The signed datagram for this frame. The first frame, and any frame
        no shift can be read from, is sent with ok false and dx, dy 0."""
        gray = frame.video.to_ndarray(format="gray")
        size = (round(gray.shape[1] * SCALE), round(gray.shape[0] * SCALE))
        shift = self._picture.step(cv2.resize(gray, size, interpolation=cv2.INTER_AREA))
        dx, dy = (shift[0] / SCALE, shift[1] / SCALE) if shift else (0.0, 0.0)
        body = write_body(
            self._seq,
            round(frame.time_s * 1000),
            round(self._clock() * 1000),
            round(dx, 3),
            round(dy, 3),
            shift is not None,
        )
        self._seq += 1
        return sign_datagram(body, self._key)


def run(key: bytes, relay_port: int, gj_port: int) -> int:
    """Listens on relay_port and sends a datagram per frame to gj_port until
    the relay stops for IDLE_S seconds or Ctrl-C. Returns 0."""
    tracker = LiveTracker(key)
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sent = failed = 0
    try:
        with RelayReader(relay_port) as reader:
            log.info("waiting for the relay on 127.0.0.1:%d, sending to :%d", relay_port, gj_port)
            for frame in reader.frames(IDLE_S, FIRST_WAIT_S):
                try:
                    out.sendto(tracker.datagram_for(frame), ("127.0.0.1", gj_port))
                    sent += 1
                except OSError as error:
                    if not failed:
                        log.warning("a datagram to port %d failed: %s", gj_port, error)
                    failed += 1
    except KeyboardInterrupt:
        pass
    finally:
        out.close()
    log.info("stopped: %d messages sent, %d failed", sent, failed)
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line; argparse exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone.drift.live",
        description="Measure the Tello's picture shift from Gjallarhorn's video relay and "
        "send each frame's shift to Gjallarhorn as a signed UDP datagram. The key is "
        "read from the environment variable HEIMDALL_TRACKER_KEY.",
    )
    parser.add_argument("--relay-port", type=int, default=RELAY_PORT, help="Gjallarhorn's relay")
    parser.add_argument("--gj-port", type=int, default=GJ_PORT, help="where Gjallarhorn listens")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Starts the tracker. Returns 2, with the reason on stderr, when the key
    or a port cannot be used."""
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
        return run(key, args.relay_port, args.gj_port)
    except OSError as error:
        log.error("cannot listen on port %d: %s", args.relay_port, error)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
