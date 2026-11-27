"""The floor demo (HMDL-50): live video from Gjallarhorn's relay with the people
count, and beside it the drone's true height, the node's state, and the
ceiling alert from the server, in Rerun.

    python -m heimdall_drone.floor --relay-port <port> --broker <host> [--model camera/tello.json]

Without a broker the feed shows as lost, and the video and the count work on
their own. This only reads Gjallarhorn's relay: it never opens the Tello's own
ports and never sends the drone or the server anything.
"""

import argparse
import logging
import os
import sys
import threading
from pathlib import Path

import av
import rerun as rr

from heimdall_drone.calibration import CalibrationError, CameraModel, Undistorter
from heimdall_drone.feed_client import BrokerSettings, FeedClient
from heimdall_drone.feed_jws import load_public_key
from heimdall_drone.feed_state import Feed, Shown
from heimdall_drone.floor_view import Display, blueprint
from heimdall_drone.frames import Frame
from heimdall_drone.people import DEFAULT_WEIGHTS, MAX_SIDE, Finder, PeopleFinder
from heimdall_drone.relay import RelayReader, check_port

log = logging.getLogger("heimdall_drone.floor")

# The repo's root, where .env and keys/ live; relative paths from .env are taken from it.
REPO = Path(__file__).resolve().parents[3]
# What the feed shows with no broker: the server is lost, so nothing is corrected.
NO_FEED = Shown(server_lost=True, node_state=None, node_age_s=None, height=None)
# The drone laptop's login password, the name .env.example gives it.
LOGIN_ENV = "MQTT_TELLO_01_PASSWORD"


class LatestFrame:
    """Holds only the newest frame the relay has given. The reader thread puts
    each frame here as it decodes; the people count takes the newest and the
    ones it was too slow for are dropped, as the README asks live steps to."""

    def __init__(self) -> None:
        """Starts empty and open."""
        self._ready = threading.Condition()
        self._frame: Frame | None = None
        self._closed = False
        self._error: BaseException | None = None
        # Frames put and then replaced before anyone took them.
        self.dropped = 0

    def put(self, frame: Frame) -> None:
        """Keeps frame as the newest, dropping the one not yet taken."""
        with self._ready:
            self.dropped += self._frame is not None
            self._frame = frame
            self._ready.notify()

    def close(self, error: BaseException | None = None) -> None:
        """Ends the stream, with the error that stopped it, if any."""
        with self._ready:
            self._closed, self._error = True, error
            self._ready.notify()

    def take(self) -> Frame | None:
        """Waits for the newest frame and returns it. Returns None once the
        stream has ended and nothing is left; raises the error that ended it."""
        with self._ready:
            self._ready.wait_for(lambda: self._frame is not None or self._closed)
            if self._frame is None:
                if self._error is not None:
                    raise self._error
                return None
            frame, self._frame = self._frame, None
            return frame


def pump(frames, latest: LatestFrame) -> None:
    """Runs on a thread: puts every frame from frames into latest, and closes
    it, with the error if reading failed. Every frame is decoded, since H.264
    needs each one; only the people count skips frames."""
    try:
        for frame in frames:
            latest.put(frame)
    except Exception as error:
        # Handed to the main thread, which raises it from take().
        latest.close(error)
    else:
        latest.close()


def undistorted(frame: Frame, undistorter: Undistorter) -> Frame:
    """The same frame with the lens's bending taken out. Raises CalibrationError
    when the frame is not the size the model is for."""
    straight = undistorter.undistort(frame.bgr())
    return Frame(frame.index, frame.time_s, av.VideoFrame.from_ndarray(straight, format="bgr24"))


class FloorDemo:
    """One frame at a time: undistort it if a model was given, count the
    people, take what the feed shows now, and show all three."""

    def __init__(
        self,
        finder: Finder,
        display: Display,
        feed: Feed | None,
        undistorter: Undistorter | None = None,
    ) -> None:
        """feed is None when there is no broker, and the feed then shows as lost."""
        self._finder = finder
        self._display = display
        self._feed = feed
        self._undistorter = undistorter

    def process(self, frame: Frame) -> int:
        """Shows frame and returns how many people were in it."""
        if self._undistorter is not None:
            frame = undistorted(frame, self._undistorter)
        people = self._finder.people(frame)
        shown = self._feed.shown() if self._feed else NO_FEED
        self._display.show(frame.time_s, frame.bgr(MAX_SIDE), people, shown)
        return len(people)


def seconds(text: str) -> float:
    """A number of seconds above 0, for argparse."""
    value = float(text)
    if not value > 0:
        raise argparse.ArgumentTypeError(f"{text} is not a number of seconds above 0")
    return value


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line; argparse exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone.floor",
        description="Show Gjallarhorn's video with the people count, the drone's true height, "
        "and the node's state from the server, in Rerun.",
    )
    parser.add_argument("--relay-port", type=int, required=True, help="Gjallarhorn's relay port")
    parser.add_argument(
        "--broker",
        default=os.environ.get("MQTT_HOST"),
        help="the MQTT broker's host (default: MQTT_HOST); with none, the feed shows as lost",
    )
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("MQTT_PORT", "8883")), help="(8883)"
    )
    parser.add_argument(
        "--ca",
        type=Path,
        default=REPO / os.environ.get("MQTT_CA_FILE", "infra/certs/ca.crt"),
        help="the broker's CA certificate (default: MQTT_CA_FILE, else infra/certs/ca.crt)",
    )
    parser.add_argument(
        "--server-key",
        type=Path,
        default=REPO / "keys" / "server.pub",
        help="the server's public key (keys/server.pub)",
    )
    parser.add_argument("--model", type=Path, help="a camera model: undistort each frame first")
    parser.add_argument("--weights", type=Path, default=DEFAULT_WEIGHTS)
    parser.add_argument("--rrd", type=Path, help="save to this Rerun file instead of a viewer")
    parser.add_argument(
        "--idle-s",
        type=seconds,
        default=10.0,
        help="stop when the relay has been silent this many seconds (10)",
    )
    return parser.parse_args(argv)


def start_feed(args: argparse.Namespace) -> tuple[Feed | None, FeedClient | None]:
    """The server's feed and its MQTT client, started; (None, None) with no
    broker. Raises ValueError when the password or the server's key is
    missing, and ssl.SSLError or OSError when the CA file cannot be used."""
    if not args.broker:
        log.warning("no broker given: the server's feed shows as lost")
        return None, None
    password = os.environ.get(LOGIN_ENV, "")
    if not password:
        raise ValueError(f"{LOGIN_ENV} is empty: the drone laptop has no broker login yet")
    feed = Feed(load_public_key(args.server_key))
    client = FeedClient(BrokerSettings(args.broker, args.port, args.ca, password), feed.on_message)
    client.start()
    return feed, client


def open_recording(rrd: Path | None) -> rr.RecordingStream:
    """The Rerun recording to log to: a spawned viewer, or the file rrd."""
    rr.init("heimdall-floor", spawn=rrd is None, default_blueprint=blueprint())
    if rrd is not None:
        rr.save(rrd, default_blueprint=blueprint())
    return rr.get_global_data_recording()


def run(args: argparse.Namespace) -> int:
    """Shows the newest frame as fast as the people count allows until the
    relay goes quiet or Ctrl-C. Returns the number of frames shown."""
    # First, so a port that is not Gjallarhorn's relay fails before the model loads.
    check_port(args.relay_port)
    feed = client = None
    latest = LatestFrame()
    shown = 0
    try:
        feed, client = start_feed(args)
        undistorter = Undistorter(CameraModel.load(args.model)) if args.model else None
        display = Display(open_recording(args.rrd))
        demo = FloorDemo(PeopleFinder(args.weights), display, feed, undistorter)
        with RelayReader(args.relay_port) as reader:
            log.info("waiting on 127.0.0.1:%d for Gjallarhorn's relay", args.relay_port)
            frames = reader.frames(args.idle_s)
            threading.Thread(target=pump, args=(frames, latest), daemon=True, name="pump").start()
            while (frame := latest.take()) is not None:
                demo.process(frame)
                shown += 1
    except KeyboardInterrupt:
        log.info("stopped by Ctrl-C")
    finally:
        if client is not None:
            client.stop()
    drops = feed.drops_total() if feed else 0
    log.info(
        "%d frames shown, %d older ones dropped, %d server messages dropped",
        shown,
        latest.dropped,
        drops,
    )
    return shown


def main(argv: list[str]) -> int:
    """Runs the demo. Returns 0, or 1 with the reason on stderr when the
    relay port, the broker settings, or the camera model cannot be used."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    try:
        run(args)
    except (CalibrationError, ValueError, OSError) as error:
        log.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
