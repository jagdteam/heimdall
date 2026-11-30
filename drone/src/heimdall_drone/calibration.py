"""The Tello's camera, calibrated: its lens bends straight lines (barrel
distortion), so the people, depth and map steps work on undistorted frames.
A clip of a printed checkerboard gives the camera matrix and distortion
coefficients, saved as JSON (drone/camera/README.md) to undistort later frames.
OpenCV (cv2) comes through ultralytics for now, not as its own dependency.

    python -m heimdall_drone.calibration --file clip.mp4 --pattern 9x6 --square-mm 25 \\
        --out drone/camera/tello.json [--every 10]
"""

import argparse
import json
import logging
import sys
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

import av
import cv2
import numpy as np

from heimdall_drone.frames import Frame
from heimdall_drone.recording import RecordingError, read_recording

log = logging.getLogger("heimdall_drone.calibration")

# The inner corners of the board, columns by rows: a board of 10 x 7 squares has 9 x 6.
Pattern = tuple[int, int]

# The ticket's bar: a calibration is good when its reprojection error is under this.
GOOD_RMS_PX = 0.5
# Fewer board views than this cannot pin the lens down.
MIN_VIEWS = 10
# A view whose corners moved less than this, on average, from the last kept view adds nothing.
MIN_SHIFT_PX = 10.0
# Radial k1, k2 and tangential p1, p2; k3 is held at 0, since it overfits a few dozen views.
FLAGS = cv2.CALIB_FIX_K3


class CalibrationError(Exception):
    """A calibration that cannot be done (too few views of the board, frames
    of different sizes), or a model file that cannot be used."""


@dataclass(frozen=True)
class CameraModel:
    """What a calibration found: the image size it holds for, the 3x3 camera
    matrix (fx, fy, cx, cy in pixels), the distortion coefficients (k1, k2, p1,
    p2, k3), the root mean square reprojection error in pixels, how many views
    of the board it used, and the board: inner corners (columns, rows) and the
    side of a square in mm."""

    width: int
    height: int
    camera_matrix: tuple[tuple[float, ...], ...]
    distortion: tuple[float, ...]
    rms_px: float
    views: int
    pattern: Pattern
    square_mm: float

    def to_json(self) -> str:
        """The model as JSON text with plain lists and keys in a fixed order."""
        return json.dumps(asdict(self), indent=2) + "\n"

    @classmethod
    def from_json(cls, text: str) -> "CameraModel":
        """The model the JSON text holds. Raises CalibrationError, naming the
        keys, when it is not JSON or lacks any."""
        try:
            data = json.loads(text)
        except ValueError as error:
            raise CalibrationError(f"the model is not valid JSON: {error}") from error
        names = list(cls.__dataclass_fields__)
        missing = [name for name in names if not isinstance(data, dict) or name not in data]
        if missing:
            raise CalibrationError(f"the model is missing {', '.join(missing)}")
        try:
            return cls(
                int(data["width"]),
                int(data["height"]),
                tuple(tuple(float(value) for value in row) for row in data["camera_matrix"]),
                tuple(float(value) for value in data["distortion"]),
                float(data["rms_px"]),
                int(data["views"]),
                (int(data["pattern"][0]), int(data["pattern"][1])),
                float(data["square_mm"]),
            )
        except (TypeError, ValueError, IndexError) as error:
            raise CalibrationError(f"the model has a value of the wrong kind: {error}") from error

    def save(self, path: Path) -> None:
        """Writes the model to path as JSON, making its folder if needed."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_json(), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "CameraModel":
        """Reads the model at path. Raises CalibrationError, naming the file,
        when it cannot be read or used."""
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as error:
            raise CalibrationError(f"{path}: cannot read it: {error}") from error
        try:
            return cls.from_json(text)
        except CalibrationError as error:
            raise CalibrationError(f"{path}: {error}") from error


def find_corners(bgr: np.ndarray, pattern: Pattern) -> np.ndarray | None:
    """The board's inner corners in the image, refined to a fraction of a
    pixel, as a (columns x rows, 1, 2) float array; None when the whole board
    is not in view."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    flags = cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE
    found, corners = cv2.findChessboardCorners(gray, pattern, flags=flags)
    if not found:
        return None
    criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01)
    # OpenCV's builds differ on whether corners come as (N, 1, 2) or (N, 2); this gives (N, 1, 2).
    refined = cv2.cornerSubPix(gray, corners.reshape(-1, 1, 2), (11, 11), (-1, -1), criteria)
    return refined.reshape(-1, 1, 2)


def _size(bgr: np.ndarray) -> tuple[int, int]:
    """An image's width and height."""
    return bgr.shape[1], bgr.shape[0]


def calibrate(
    frames: Iterable[Frame],
    pattern: Pattern,
    square_mm: float,
    every: int = 1,
    max_views: int = 40,
) -> CameraModel:
    """Calibrates the camera from every every-th frame where the whole board is
    found, leaving out views that barely moved from the last kept one, using up
    to max_views spread evenly across the whole clip. Raises CalibrationError
    when fewer than MIN_VIEWS views were found or the frames differ in size."""
    kept: list[np.ndarray] = []
    size: tuple[int, int] | None = None
    read = 0
    for frame in frames:
        read += 1
        if (read - 1) % every:
            continue
        bgr = frame.bgr()
        size = size or _size(bgr)
        if _size(bgr) != size:
            raise CalibrationError(
                f"frame {frame.index} is {_describe(_size(bgr))}, not {_describe(size)} as before"
            )
        corners = find_corners(bgr, pattern)
        if corners is not None and not _near_duplicate(corners, kept):
            kept.append(corners)
    if size is None or len(kept) < MIN_VIEWS:
        raise CalibrationError(
            f"found the {pattern[0]}x{pattern[1]} board in only {len(kept)} usable views "
            f"of {read} frames, and {MIN_VIEWS} are needed: film it again from more angles"
        )
    return _fit(_spread(kept, max_views), size, pattern, square_mm)


def _spread(views: list[np.ndarray], count: int) -> list[np.ndarray]:
    """Up to count views, evenly spaced from the first to the last."""
    picks = np.unique(np.linspace(0, len(views) - 1, min(count, len(views))).round().astype(int))
    return [views[i] for i in picks]


def _describe(size: tuple[int, int]) -> str:
    """A size as WIDTHxHEIGHT."""
    return f"{size[0]}x{size[1]}"


def _near_duplicate(corners: np.ndarray, kept: list[np.ndarray]) -> bool:
    """Whether the corners moved less than MIN_SHIFT_PX on average from the last kept view."""
    return bool(kept) and float(np.linalg.norm(corners - kept[-1], axis=-1).mean()) < MIN_SHIFT_PX


def _fit(
    views: list[np.ndarray], size: tuple[int, int], pattern: Pattern, square_mm: float
) -> CameraModel:
    """Runs OpenCV's calibration on the corners of the kept views."""
    board = np.zeros((pattern[0] * pattern[1], 3), np.float32)
    board[:, :2] = np.mgrid[0 : pattern[0], 0 : pattern[1]].T.reshape(-1, 2) * square_mm
    rms, matrix, distortion, _, _ = cv2.calibrateCamera(
        [board] * len(views), views, size, None, None, flags=FLAGS
    )
    return CameraModel(
        size[0],
        size[1],
        tuple(tuple(float(value) for value in row) for row in matrix),
        tuple(float(value) for value in distortion.ravel()),
        float(rms),
        len(views),
        pattern,
        float(square_mm),
    )


class Undistorter:
    """Straightens frames from the camera a model describes. The remap tables
    are made once, for the model's image size. With alpha 0 the result is
    cropped to the pixels that are all real (no black edges); with alpha 1 it
    keeps every source pixel, black edges and all. camera_matrix is the matrix
    of the undistorted frames, for the steps that need it."""

    def __init__(self, model: CameraModel, alpha: float = 0.0) -> None:
        """Makes the remap tables for the model's image size."""
        self._size = (model.width, model.height)
        matrix = np.array(model.camera_matrix)
        distortion = np.array(model.distortion)
        self.camera_matrix, _ = cv2.getOptimalNewCameraMatrix(matrix, distortion, self._size, alpha)
        self._maps = cv2.initUndistortRectifyMap(
            matrix, distortion, None, self.camera_matrix, self._size, cv2.CV_16SC2
        )

    def undistort(self, bgr: np.ndarray) -> np.ndarray:
        """The frame with the lens's bending taken out, the same size.
        Raises CalibrationError when the frame is not the model's size."""
        if _size(bgr) != self._size:
            raise CalibrationError(
                f"the frame is {_describe(_size(bgr))} but the model is for {_describe(self._size)}"
            )
        return cv2.remap(bgr, *self._maps, cv2.INTER_LINEAR)


def _pattern(text: str) -> Pattern:
    """Reads 9x6 as 9 columns by 6 rows of inner corners."""
    parts = text.lower().split("x")
    if len(parts) != 2 or not all(part.isdigit() and int(part) >= 2 for part in parts):
        raise argparse.ArgumentTypeError(f"{text!r} is not COLSxROWS inner corners, like 9x6")
    return int(parts[0]), int(parts[1])


def _positive(text: str) -> float:
    """Reads a number above 0."""
    try:
        value = float(text)
    except ValueError:
        value = 0.0
    if not value > 0:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number above 0")
    return value


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line; argparse exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone.calibration",
        description="Calibrate the Tello's camera from a clip of a checkerboard.",
    )
    parser.add_argument("--file", type=Path, required=True, help="a clip of the board")
    parser.add_argument(
        "--pattern", type=_pattern, required=True, help="inner corners, COLSxROWS, like 9x6"
    )
    parser.add_argument(
        "--square-mm", type=_positive, required=True, help="the side of one square, in mm"
    )
    parser.add_argument("--out", type=Path, required=True, help="where to write the model JSON")
    parser.add_argument("--every", type=int, default=10, help="look at every Nth frame (10)")
    args = parser.parse_args(argv)
    if args.every < 1:
        parser.error(f"--every must be 1 or more, not {args.every}")
    return args


def main(argv: list[str]) -> int:
    """Calibrates from a clip and writes the model: 0, with a warning when the
    error is above the bar, or 1 with why in the log when that cannot be done."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    seen = 0

    def counted() -> Iterator[Frame]:
        nonlocal seen
        for frame in read_recording(args.file):
            seen += 1
            yield frame

    try:
        model = calibrate(counted(), args.pattern, args.square_mm, every=args.every)
        model.save(args.out)
    except (CalibrationError, RecordingError, av.error.FFmpegError, OSError) as error:
        log.error("%s", error)
        return 1
    if model.rms_px >= GOOD_RMS_PX:
        log.warning("the error is not under %s px, so film the board again", GOOD_RMS_PX)
    print(
        f"calibrated from {model.views} views of {seen} frames, "
        f"rms reprojection error {model.rms_px:.2f} px, wrote {args.out}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
