"""python -m heimdall_drone.slam: feeds the drone's video to the ORB-SLAM3
runner and shows the room map live in Rerun.

    python -m heimdall_drone.slam --file flight.mp4
    python -m heimdall_drone.slam --relay-port 11116

--rrd room.rrd saves to a file instead of opening the viewer. It reads video
only from a recording or Gjallarhorn's relay (a copy port, see video_copy),
never from the Tello (CLAUDE.md)."""

import argparse
import logging
import os
import shlex
import sys
from pathlib import Path

from heimdall_drone.recording import RecordingError, read_recording
from heimdall_drone.relay import RelayReader, check_port
from heimdall_drone.slam.bridge import SlamBridge
from heimdall_drone.slam.viewer import SlamViewer

log = logging.getLogger("heimdall_drone.slam")

# The first copy port video_copy's README example gives, for the SLAM reader.
DEFAULT_RELAY_PORT = 11116
# The Tello's picture size and frame rate; the runner's settings file matches.
DEFAULT_WIDTH, DEFAULT_HEIGHT, DEFAULT_FPS = 960, 720, 30.0
# The runner's Docker command as an argument list (never a shell string, so it
# is the same on Windows), and where the image keeps its files.
DEFAULT_RUNNER_CMD = ["docker", "run", "--rm", "-i", "heimdall-orbslam3"]
DEFAULT_VOCABULARY = "/opt/ORB_SLAM3/Vocabulary/ORBvoc.txt"
DEFAULT_SETTINGS = "/opt/heimdall/tello.yaml"


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line; argparse exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone.slam",
        description="Feed the drone's video to the ORB-SLAM3 runner and show the map in Rerun.",
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--file", type=Path, help="a recorded flight's MP4 (every frame is fed)")
    source.add_argument(
        "--relay-port",
        type=int,
        default=DEFAULT_RELAY_PORT,
        help=f"the local UDP copy port to read live video from (default {DEFAULT_RELAY_PORT})",
    )
    parser.add_argument("--rrd", type=Path, help="save to this .rrd file instead of opening Rerun")
    parser.add_argument("--fps", type=float, default=DEFAULT_FPS, help="frame rate (default 30)")
    parser.add_argument("--width", type=int, default=DEFAULT_WIDTH, help="runner frame width")
    parser.add_argument("--height", type=int, default=DEFAULT_HEIGHT, help="runner frame height")
    parser.add_argument(
        "--runner-cmd",
        help="the runner's command up to its vocabulary argument, as one quoted string; "
        "the vocabulary, settings, width, height and fps are added after it "
        f"(default: {' '.join(DEFAULT_RUNNER_CMD)})",
    )
    parser.add_argument("--vocabulary", default=DEFAULT_VOCABULARY, help="vocabulary path")
    parser.add_argument("--settings", default=DEFAULT_SETTINGS, help="settings yaml path")
    parser.add_argument(
        "--idle-s",
        type=float,
        default=5.0,
        help="live: stop once the video has been silent this many seconds (default 5)",
    )
    return parser.parse_args(argv)


def split_command(text: str, posix: bool = os.name != "nt") -> list[str]:
    """Splits a --runner-cmd string into an argument list. On Windows
    (posix=False) a backslash is a path separator, not an escape, so quotes are
    kept by shlex and stripped here."""
    parts = shlex.split(text, posix=posix)
    return parts if posix else [part.strip('"') for part in parts]


def run(args: argparse.Namespace, viewer: SlamViewer) -> SlamBridge:
    """Runs the bridge on the chosen video source and returns it, with its counts."""
    runner = DEFAULT_RUNNER_CMD if args.runner_cmd is None else split_command(args.runner_cmd)
    command = [*runner, args.vocabulary, args.settings]
    live = args.file is None
    bridge = SlamBridge(command, args.width, args.height, args.fps, viewer, drop_old=live)
    if not live:
        bridge.run(read_recording(args.file))
        return bridge
    with RelayReader(args.relay_port) as reader:
        log.info("waiting on 127.0.0.1:%d for the video", args.relay_port)
        bridge.run(reader.frames(args.idle_s))
    return bridge


def main(argv: list[str]) -> int:
    """Runs a session and prints its summary line. Returns 0, 1 when the video
    or the runner could not be used (reason on stderr), 2 for a port it may not read."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    try:
        if args.file is None:
            check_port(args.relay_port)
    except ValueError as error:
        print(f"heimdall_drone.slam: {error}", file=sys.stderr)
        return 2
    viewer = SlamViewer(args.width, args.height, args.fps, args.rrd)
    try:
        bridge = run(args, viewer)
    except (RecordingError, ValueError, OSError) as error:
        log.error("%s", error)
        return 1
    finally:
        viewer.close()
    print(bridge.stats.summary())
    return 1 if bridge.failed.is_set() else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
