"""python -m heimdall_drone.beacon.offline: runs the beacon finder over a
recorded flight and prints, for each second of it, in how many frames the
beacon was found and the median dx, dy, ds (full-frame pixels) where it was,
so a hand-flown test at 1, 2 and 3 m can be judged right away. It can also
save a row per frame (--csv) and a video with the blobs drawn (--debug-mp4)."""

import argparse
import logging
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import av
import cv2

from heimdall_drone.beacon.finder import Beacon, BeaconFinder, Blob
from heimdall_drone.beacon.picture import Look, look
from heimdall_drone.recording import RecordingError, read_recording

log = logging.getLogger("heimdall_drone.beacon.offline")

# The debug video's frame rate: the Tello's.
DEBUG_FPS = 30
# Debug drawing colours (blue, green, red): every blinking blob, the beacon's.
CANDIDATE, CHOSEN = (0, 255, 255), (0, 255, 0)


@dataclass(frozen=True)
class Row:
    """One frame's answer: its time in seconds from the recording's start,
    the beacon in full-frame pixels, and how many blinking blobs were seen."""

    time_s: float
    beacon: Beacon
    blobs: int

    def csv(self) -> str:
        """The row as CSV: time_s,ok,dx,dy,ds,blobs."""
        b = self.beacon
        ok = "true" if b.ok else "false"
        return f"{self.time_s:.3f},{ok},{b.dx:.1f},{b.dy:.1f},{b.ds:.1f},{self.blobs}"


class DebugVideo:
    """An MP4 of the searched (shrunk) frames with every blinking blob ringed,
    the beacon's blobs ringed thicker and joined, and its numbers written on."""

    def __init__(self, path: str) -> None:
        """Opens the file; the size is set by the first frame. Raises OSError
        or av's error when it cannot be written."""
        self._container = av.open(path, "w", format="mp4")
        self._stream: av.VideoStream | None = None
        self._count = 0

    def write(self, seen: Look, candidates: tuple[Blob, ...], row: Row) -> None:
        """Draws one frame's blobs and numbers and adds it to the video."""
        image = seen.image.copy()
        height, width = image.shape[:2]
        if self._stream is None:
            options = {"preset": "ultrafast"}
            self._stream = self._container.add_stream("libx264", rate=DEBUG_FPS, options=options)
            self._stream.width, self._stream.height, self._stream.pix_fmt = width, height, "yuv420p"
        cv2.drawMarker(image, (width // 2, height // 2), (255, 255, 255), cv2.MARKER_CROSS, 12)
        for blob in candidates:
            cv2.circle(image, (round(blob.x), round(blob.y)), 8, CANDIDATE, 1)
        points = [(round(blob.x), round(blob.y)) for blob in seen.small.blobs]
        for point in points:
            cv2.circle(image, point, 10, CHOSEN, 2)
        if len(points) == 2:
            cv2.line(image, points[0], points[1], CHOSEN, 1)
        b = row.beacon
        text = f"{row.time_s:6.2f}s {'FOUND' if b.ok else '-'} dx {b.dx:.0f} dy {b.dy:.0f} "
        cv2.putText(image, text + f"ds {b.ds:.0f}", (6, 18), 0, 0.5, CHOSEN, 1, cv2.LINE_AA)
        video = av.VideoFrame.from_ndarray(image, format="bgr24").reformat(format="yuv420p")
        video.pts, video.time_base = self._count, Fraction(1, DEBUG_FPS)
        self._count += 1
        self._container.mux(self._stream.encode(video))

    def close(self) -> None:
        """Finishes the video and closes the file."""
        if self._stream is not None:
            self._container.mux(self._stream.encode(None))
        self._container.close()


def measure(path: Path, debug: DebugVideo | None = None) -> list[Row]:
    """Runs a new finder over every frame of the recording at path and
    returns a row per frame, drawing each into debug if given. Raises
    RecordingError when the file cannot be read."""
    finder = BeaconFinder()
    rows = []
    for frame in read_recording(path):
        seen = look(finder, frame)
        row = Row(frame.time_s, seen.full, len(finder.candidates))
        rows.append(row)
        if debug:
            debug.write(seen, finder.candidates, row)
    return rows


def per_second(rows: list[Row]) -> list[str]:
    """A line per whole second of the recording: the second, frames found of
    frames seen, and the median dx, dy, ds over the frames found ('-' if none)."""
    seconds: dict[int, list[Row]] = defaultdict(list)
    for row in rows:
        seconds[int(row.time_s)].append(row)
    lines = [f"{'s':>4} {'found':>6} {'dx':>7} {'dy':>7} {'ds':>6}"]
    for second, group in sorted(seconds.items()):
        found = [row.beacon for row in group if row.beacon.ok]
        if found:
            dx, dy, ds = (
                statistics.median(getattr(b, name) for b in found) for name in ("dx", "dy", "ds")
            )
            numbers = f"{dx:7.1f} {dy:7.1f} {ds:6.1f}"
        else:
            numbers = f"{'-':>7} {'-':>7} {'-':>6}"
        lines.append(f"{second:>4} {len(found):>2}/{len(group):<3} {numbers}")
    total = sum(row.beacon.ok for row in rows)
    share = 100 * total / len(rows) if rows else 0.0
    lines.append(f"found in {total} of {len(rows)} frames ({share:.0f}%)")
    return lines


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line; argparse exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone.beacon.offline",
        description="Run the beacon finder over a recorded flight and print, per second, "
        "whether the node's blinking LEDs were found and where.",
    )
    parser.add_argument("--file", required=True, type=Path, help="Gjallarhorn's MP4 recording")
    parser.add_argument("--csv", type=Path, help="save a row per frame to this CSV file")
    parser.add_argument("--debug-mp4", help="save the searched frames with the blobs drawn")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Measures the recording and prints the summary. Returns 2, with the
    reason on stderr, when the recording or an output file cannot be used."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    try:
        debug = DebugVideo(args.debug_mp4) if args.debug_mp4 else None
    except (OSError, av.error.FFmpegError) as error:
        log.error("cannot write the debug video %s: %s", args.debug_mp4, error)
        return 2
    try:
        rows = measure(args.file, debug)
    except RecordingError as error:
        log.error("%s", error)
        return 2
    finally:
        if debug:
            debug.close()
    print("\n".join(per_second(rows)))
    if args.csv:
        try:
            args.csv.write_text(
                "time_s,ok,dx,dy,ds,blobs\n" + "".join(r.csv() + "\n" for r in rows)
            )
        except OSError as error:
            log.error("cannot write the CSV %s: %s", args.csv, error)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
