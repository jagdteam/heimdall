"""Quick live map: the drone's path and a sparse map of tracked corners, in
Rerun, from Gjallarhorn's video or a recording. Shape only, not to scale.

    python -m heimdall_drone.slam_lite --relay-port 11116
    python -m heimdall_drone.slam_lite --file flight.mp4 [--rrd map.rrd]

With --relay-port, start a copy first (heimdall_drone.video_copy) when
another reader needs the same video."""

import argparse
import shutil
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

import cv2
import numpy as np
import rerun as rr

from heimdall_drone.frames import Frame
from heimdall_drone.recording import RecordingError, read_recording
from heimdall_drone.relay import RelayReader, check_port
from heimdall_drone.slam_lite.odometry import APPROX_CX, APPROX_CY, APPROX_FX, Odometry

# Send the map points to the viewer every this many frames, not every frame,
# so a long flight does not flood it.
POINTS_EVERY = 15
# The live relay counts as ended after this long with nothing arriving.
RELAY_IDLE_S = 5.0
# Live, a frame older than this when its turn comes is skipped, so the map
# keeps up with the drone on a slower laptop.
MAX_LAG_S = 0.5


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line: one video source, and where the view goes."""
    parser = argparse.ArgumentParser(prog="python -m heimdall_drone.slam_lite")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", type=Path, help="a recorded flight video")
    source.add_argument("--relay-port", type=int, help="a local port with Gjallarhorn's video")
    parser.add_argument("--rrd", type=Path, help="save to this file instead of opening Rerun")
    return parser.parse_args(argv)


def viewer_executable() -> str | None:
    """The Rerun viewer installed next to this Python (the virtualenv's bin or
    Scripts folder), so it opens even when the virtualenv is not activated and
    its folder is not on PATH. None lets Rerun search PATH."""
    return shutil.which("rerun", path=str(Path(sys.executable).parent))


def frames_from(args: argparse.Namespace) -> Iterator[Frame]:
    """The frames of the recording or the live relay."""
    if args.file is not None:
        yield from read_recording(args.file)
        return
    with RelayReader(args.relay_port) as reader:
        yield from reader.frames(idle_s=RELAY_IDLE_S)


def log_static() -> None:
    """The world's axes (camera convention: x right, y down, z forward) and the
    camera's approximate lens, set once."""
    rr.log("world", rr.ViewCoordinates.RDF, static=True)
    rr.log(
        "world/camera/image",
        rr.Pinhole(
            focal_length=APPROX_FX,
            principal_point=[APPROX_CX, APPROX_CY],
            width=960,
            height=720,
        ),
        static=True,
    )


def log_frame(odometry: Odometry, frame: Frame, bgr: np.ndarray) -> None:
    """The camera's pose, its picture, the path so far, the tracking state,
    and now and then the map."""
    rr.set_time("frame", sequence=frame.index)
    pose = odometry.pose
    rr.log("world/camera", rr.Transform3D(translation=pose[:3, 3], mat3x3=pose[:3, :3]))
    rr.log("world/camera/image", rr.Image(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)))
    rr.log("world/path", rr.LineStrips3D([np.array(odometry.path)], colors=[[255, 170, 0]]))
    share = 100.0 * odometry.tracked_frames / max(odometry.frames, 1)
    rr.log("tracking/share_pct", rr.Scalars(share))
    rr.log("tracking/state", rr.TextLog("tracking" if odometry.tracking else "lost"))
    if frame.index % POINTS_EVERY == 0 and len(odometry.points):
        rr.log("world/map", rr.Points3D(odometry.points, radii=0.01, colors=[[90, 200, 255]]))


def run(
    frames: Iterable[Frame], max_lag_s: float | None = None, clock: Callable[[], float] = time.time
) -> tuple[Odometry, int]:
    """Runs the odometry over the frames, logging each one to Rerun. Live
    (max_lag_s set), a frame that arrived more than max_lag_s ago is skipped,
    so a slow laptop shows the drone now instead of falling further behind;
    every frame is still decoded, since H.264 needs them all. Returns the
    odometry and how many frames were skipped."""
    odometry = Odometry()
    skipped = 0
    log_static()
    for frame in frames:
        if max_lag_s is not None and clock() - frame.time_s > max_lag_s:
            skipped += 1
            continue
        bgr = frame.video.to_ndarray(format="bgr24")
        odometry.feed(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY))
        log_frame(odometry, frame, bgr)
    if len(odometry.points):
        rr.log("world/map", rr.Points3D(odometry.points, radii=0.01, colors=[[90, 200, 255]]))
    return odometry, skipped


def main(argv: list[str]) -> int:
    """Runs the quick map and prints one summary line. Returns 0, or 2 for a
    bad port or a video that cannot be read."""
    args = parse_args(argv)
    try:
        if args.relay_port is not None:
            check_port(args.relay_port)
        rr.init("heimdall-slam-lite")
        if args.rrd is None:
            rr.spawn(executable_path=viewer_executable())
        else:
            rr.save(args.rrd)
        live_lag = MAX_LAG_S if args.relay_port is not None else None
        odometry, skipped = run(frames_from(args), live_lag)
    except (ValueError, RecordingError) as error:
        print(f"slam_lite: {error}", file=sys.stderr)
        return 2
    share = 100.0 * odometry.tracked_frames / max(odometry.frames, 1)
    print(
        f"{odometry.frames} frames, tracked {share:.1f}%, {len(odometry.path) - 1} keyframe steps, "
        f"{len(odometry.points)} map points (shape only, not to scale)"
        + (f", {skipped} frames skipped to stay live" if args.relay_port is not None else "")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
