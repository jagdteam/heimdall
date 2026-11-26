"""python -m heimdall_drone.drift.replay: sends a recording's H.264 to a local
UDP port the way Gjallarhorn's relay does (raw Annex B in 1460-byte
datagrams, each frame at its recorded time), so the live tracker can be
tested with no drone."""

import argparse
import logging
import socket
import sys
import time
from pathlib import Path

import av

from heimdall_drone.relay import check_port

log = logging.getLogger("heimdall_drone.drift.replay")

RELAY_PORT = 11112
# The size of each datagram the Tello sends its video in.
DATAGRAM = 1460


def annex_b_frames(path: Path):
    """Yields (seconds from the first frame, the frame's bytes as Annex B,
    with the parameter sets before each keyframe) for each frame of the video."""
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        to_annex_b = av.bitstream.BitStreamFilterContext("h264_mp4toannexb", stream)
        start: float | None = None
        for packet in container.demux(stream):
            if packet.pts is None:
                continue
            time_s = float(packet.pts * stream.time_base)
            start = time_s if start is None else start
            for converted in to_annex_b.filter(packet):
                yield time_s - start, bytes(converted)


def replay(path: Path, port: int, seconds: float | None) -> int:
    """Sends the recording to 127.0.0.1:port at its frame times, for at most
    `seconds` of it (None: all). Returns how many frames were sent."""
    sent = 0
    began = time.perf_counter()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as out:
        for time_s, data in annex_b_frames(path):
            if seconds is not None and time_s >= seconds:
                break
            wait = began + time_s - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            for start in range(0, len(data), DATAGRAM):
                out.sendto(data[start : start + DATAGRAM], ("127.0.0.1", port))
            sent += 1
    return sent


def main(argv: list[str]) -> int:
    """Replays the recording. Returns 0, or 2 for a port it may not send to,
    or 1 when the video cannot be read."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone.drift.replay",
        description="Send a recording's H.264 to a local port as Gjallarhorn's relay does.",
    )
    parser.add_argument("video", type=Path, help="the recorded video (.mp4)")
    parser.add_argument("--port", type=int, default=RELAY_PORT, help="the port to send to")
    parser.add_argument("--seconds", type=float, help="send only this much of the recording")
    args = parser.parse_args(argv)
    try:
        check_port(args.port)
    except ValueError as error:
        log.error("%s", error)
        return 2
    try:
        sent = replay(args.video, args.port, args.seconds)
    except (av.error.FFmpegError, OSError) as error:
        log.error("%s: %s", args.video, error)
        return 1
    log.info("sent %d frames to port %d", sent, args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
