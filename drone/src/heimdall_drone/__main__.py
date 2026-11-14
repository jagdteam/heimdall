"""python -m heimdall_drone: reads the Tello's video from Gjallarhorn's relay
or from a recorded flight and prints one line on what came through: how many
frames, their size, their times, the frame rate, and the longest gap."""

import argparse
import logging
import sys
from collections.abc import Iterable
from pathlib import Path

from heimdall_drone.frames import Frame
from heimdall_drone.recording import RecordingError, read_recording
from heimdall_drone.relay import RelayReader

log = logging.getLogger("heimdall_drone")


class FrameSummary:
    """Counts frames as they come and sums them up in one line."""

    def __init__(self) -> None:
        """Starts with no frames."""
        self.count = 0
        self._size = (0, 0)
        self._first = self._last = 0.0
        self._longest_gap = 0.0

    def add(self, frame: Frame) -> None:
        """Counts one more frame, keeping the first and last times and the
        longest gap between two frames in a row."""
        if self.count == 0:
            self._first = frame.time_s
            self._size = (frame.width, frame.height)
        else:
            self._longest_gap = max(self._longest_gap, frame.time_s - self._last)
        self._last = frame.time_s
        self.count += 1

    def line(
        self, skipped: int | None = None, corrupt: int | None = None, errors: int | None = None
    ) -> str:
        """The summary, with what the relay skipped, decoded with damage, and
        could not decode, when given."""
        if self.count == 0:
            return "no frames"
        width, height = self._size
        parts = [f"{self.count} frames", f"{width}x{height}"]
        parts.append(f"{self._first:.3f} s to {self._last:.3f} s")
        if self._last > self._first:
            parts.append(f"{(self.count - 1) / (self._last - self._first):.1f} fps")
            parts.append(f"longest gap {self._longest_gap:.3f} s")
        if skipped is not None:
            parts.append(f"{skipped} frames skipped before the first keyframe")
        if corrupt is not None:
            parts.append(f"{corrupt} corrupt")
        if errors is not None:
            parts.append(f"{errors} refused by the decoder")
        return ", ".join(parts)


def seconds(text: str) -> float:
    """A number of seconds above 0, for argparse; 0 or less would stop
    reading the relay at once."""
    value = float(text)
    # Written so NaN, which fails every comparison, is refused too.
    if not value > 0:
        raise argparse.ArgumentTypeError(f"{text} is not a number of seconds above 0")
    return value


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line; argparse exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone",
        description="Read the Tello's video from Gjallarhorn's relay or a recording, "
        "and print how many frames came through and when.",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", type=Path, help="a recorded flight's MP4")
    source.add_argument("--relay-port", type=int, help="the local UDP port Gjallarhorn relays to")
    parser.add_argument(
        "--idle-s",
        type=seconds,
        default=5.0,
        help="once the relay has started, stop when nothing has arrived for this many "
        "seconds (default 5)",
    )
    return parser.parse_args(argv)


def summarize(frames: Iterable[Frame], summary: FrameSummary) -> None:
    """Adds every frame to summary; Ctrl-C stops early and keeps what came through."""
    try:
        for frame in frames:
            summary.add(frame)
    except KeyboardInterrupt:
        log.info("stopped by Ctrl-C")


def main(argv: list[str]) -> int:
    """Reads the chosen source and prints its summary. Returns 0, or 1 with
    the reason on stderr when the source cannot be read."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    summary = FrameSummary()
    try:
        if args.file is not None:
            summarize(read_recording(args.file), summary)
            print(summary.line())
            return 0
        with RelayReader(args.relay_port) as reader:
            log.info("waiting on 127.0.0.1:%d for Gjallarhorn's relay", args.relay_port)
            summarize(reader.frames(args.idle_s), summary)
            decoder = reader.decoder
            print(summary.line(decoder.skipped, decoder.corrupt, decoder.errors))
            return 0
    except (RecordingError, ValueError, OSError) as error:
        log.error("%s", error)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
