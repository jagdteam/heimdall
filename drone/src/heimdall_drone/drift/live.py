"""python -m heimdall_drone.drift.live: the live drift tracker (drift-hold plan,
step C3). Reads the Tello's video from Gjallarhorn's relay, measures how far
the picture moved since the previous frame, and sends each frame's shift to
Gjallarhorn as one signed UDP datagram on this machine. It only sends
measurements; it sends the drone nothing."""

import argparse
import json
import logging
import math
import os
import socket
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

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


class NewestFrame:
    """A one-frame mailbox between the thread that decodes the relay's video
    and the one that measures it. A frame put while the last one is still
    waiting replaces it, and is counted in skipped: the tracker never works
    through a backlog, so a message is never older than one measurement."""

    def __init__(self) -> None:
        """Starts empty and open, with nothing skipped."""
        self._frame: Frame | None = None
        self._closed = False
        self._changed = threading.Condition()
        self.skipped = 0

    def put(self, frame: Frame) -> None:
        """Leaves frame for the tracker, replacing (and counting) one still waiting."""
        with self._changed:
            if self._frame is not None:
                self.skipped += 1
            self._frame = frame
            self._changed.notify()

    def close(self) -> None:
        """Says no more frames are coming; get() returns None once it is empty."""
        with self._changed:
            self._closed = True
            self._changed.notify()

    def get(self) -> Frame | None:
        """Waits for a frame and takes it, or returns None when closed and empty."""
        with self._changed:
            self._changed.wait_for(lambda: self._frame is not None or self._closed)
            frame, self._frame = self._frame, None
            return frame


class LiveTracker:
    """Turns frames into signed datagrams: each frame's shift since the last
    frame given to it (which is the one before unless frames were skipped, and
    then the shift across the gap), in full-frame pixels, numbered from 0."""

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
        move = self._picture.measure(cv2.resize(gray, size, interpolation=cv2.INTER_AREA))
        dx, dy = (move.dx / SCALE, move.dy / SCALE) if move else (0.0, 0.0)
        ds = round(move.scale, 5) if move and math.isfinite(move.scale) else None
        body = write_body(
            self._seq,
            round(frame.time_s * 1000),
            round(self._clock() * 1000),
            round(dx, 3),
            round(dy, 3),
            move is not None,
            ds,
        )
        self._seq += 1
        return sign_datagram(body, self._key)


class Recorder:
    """Saves each message the tracker sends as one CSV row, so a flight's live
    numbers can be checked afterwards. Each row is read back from the message's
    own body, so it always matches what was sent."""

    HEADER = "seq,ts,sent,dx,dy,ok,ds"

    def __init__(self, path: str | Path) -> None:
        """Opens the file (replacing any old one) and writes the header; raises
        OSError when it cannot be opened."""
        self._file: TextIO = open(path, "w", encoding="ascii", newline="")  # noqa: SIM115
        self._file.write(self.HEADER + "\n")
        self._file.flush()

    def write(self, datagram: bytes) -> None:
        """Writes the row for a datagram that was sent, and flushes it so a
        crash keeps it."""
        body = json.loads(datagram.rsplit(b".", 1)[0])
        ok = "true" if body["ok"] else "false"
        row = [
            body["seq"],
            body["ts"],
            body["sent"],
            body["dx"],
            body["dy"],
            ok,
            body.get("ds", 1.0),
        ]
        self._file.write(",".join(str(value) for value in row) + "\n")
        self._file.flush()

    def close(self) -> None:
        """Closes the file."""
        self._file.close()


def run(key: bytes, relay_port: int, gj_port: int, record: Recorder | None = None) -> int:
    """Listens on relay_port and sends a datagram per measured frame to
    gj_port until the relay stops for IDLE_S seconds or Ctrl-C. Frames are
    decoded on a thread of their own and the tracker always takes the newest,
    skipping any it is behind on. Each message sent is then written to record, if
    given. Returns 0."""
    tracker = LiveTracker(key)
    out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    newest = NewestFrame()
    sent = failed = 0
    problem: list[OSError] = []
    try:
        with RelayReader(relay_port) as reader:
            log.info("waiting for the relay on 127.0.0.1:%d, sending to :%d", relay_port, gj_port)

            def decode() -> None:
                """Hands each decoded frame to the tracker, then closes the mailbox."""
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
        prog="python -m heimdall_drone.drift.live",
        description="Measure the Tello's picture shift from Gjallarhorn's video relay and "
        "send each frame's shift to Gjallarhorn as a signed UDP datagram. The key is "
        "read from the environment variable HEIMDALL_TRACKER_KEY.",
    )
    parser.add_argument("--relay-port", type=int, default=RELAY_PORT, help="Gjallarhorn's relay")
    parser.add_argument("--gj-port", type=int, default=GJ_PORT, help="where Gjallarhorn listens")
    parser.add_argument("--record", help="save every message sent as a row of this CSV file")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Starts the tracker. Returns 2, with the reason on stderr, when the key,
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
