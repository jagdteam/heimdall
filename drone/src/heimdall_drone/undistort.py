"""A by-eye check of a camera model: one frame of a recording, as it came and
with the lens's bending taken out, side by side in a PNG. Straight edges (a
door frame, a tabletop, a checkerboard's rows) should be straight on the right.

    python -m heimdall_drone.undistort --file clip.mp4 --model camera/tello.json \\
        --frame 120 --out check.png
"""

import argparse
import logging
import sys
from pathlib import Path

import av
import cv2
import numpy as np

from heimdall_drone.camera_model import CalibrationError, CameraModel, Undistorter
from heimdall_drone.recording import RecordingError, read_recording

log = logging.getLogger("heimdall_drone.undistort")

# The width in pixels of the bar between the two halves, and its color (blue, green, red).
DIVIDER_PX = 4
DIVIDER_BGR = (0, 200, 255)


class UndistortError(Exception):
    """A frame that cannot be checked: past the end of the clip, or not savable."""


def frame_at(path: Path, number: int) -> np.ndarray:
    """Frame number (counted from 0) of the recording at path, as a BGR array.
    Raises UndistortError, saying how many frames the clip has, when it ends first."""
    count = 0
    for frame in read_recording(path):
        if frame.index == number:
            return frame.bgr()
        count += 1
    raise UndistortError(f"frame {number} is past the end of {path.name}, which has {count} frames")


def side_by_side(original: np.ndarray, corrected: np.ndarray) -> np.ndarray:
    """The two images of one size next to each other with a thin divider between."""
    divider = np.full((original.shape[0], DIVIDER_PX, 3), DIVIDER_BGR, np.uint8)
    return np.hstack([original, divider, corrected])


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line; argparse exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone.undistort",
        description="Save a frame as it came and undistorted, side by side, to check by eye.",
    )
    parser.add_argument("--file", type=Path, required=True, help="a recording")
    parser.add_argument("--model", type=Path, required=True, help="a model made by calibration")
    parser.add_argument("--frame", type=int, default=0, help="which frame, from 0 (0)")
    parser.add_argument("--out", type=Path, required=True, help="the PNG to write")
    args = parser.parse_args(argv)
    if args.frame < 0:
        parser.error(f"--frame must be 0 or more, not {args.frame}")
    return args


def main(argv: list[str]) -> int:
    """Writes the check image. Returns 0, or 1, with why in the log, when the
    model or clip cannot be read, the frame is past the clip's end, or the
    clip's frame size is not the model's."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    try:
        undistorter = Undistorter(CameraModel.load(args.model))
        original = frame_at(args.file, args.frame)
        image = side_by_side(original, undistorter.undistort(original))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        if not cv2.imwrite(str(args.out), image):
            raise UndistortError(f"{args.out}: cannot write the image")
    except (CalibrationError, UndistortError, RecordingError, av.error.FFmpegError, OSError) as e:
        log.error("%s", e)
        return 1
    height, width = original.shape[:2]
    print(f"frame {args.frame} of {args.file.name}, {width}x{height}, saved {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
