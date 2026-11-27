"""The Tello's camera, calibrated: its lens bends straight lines (barrel
distortion), so the people, depth and map steps work on undistorted frames.
A clip of a printed checkerboard gives the camera matrix and distortion
coefficients, saved as JSON (drone/camera/README.md) to undistort later frames.

A low error alone does not prove a calibration: a board kept nearly face-on fits
almost any focal length (decision 0007, step 2). So the focal length must also
hold across halves of the views, with the board tilted 30 degrees in enough of them.

    python -m heimdall_drone.calibration --file clip.mp4 --pattern 9x6 --square-mm 25 \\
        --out drone/camera/tello.json [--every 10]
"""

import argparse
import logging
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import av
import cv2
import numpy as np

from heimdall_drone.camera_model import (
    CalibrationError,
    CameraModel,
    Pattern,
    describe_size,
    size_of,
)
from heimdall_drone.frames import Frame
from heimdall_drone.recording import RecordingError, read_recording

log = logging.getLogger("heimdall_drone.calibration")

# The ticket's bar: a calibration is good when its reprojection error is under this.
GOOD_RMS_PX = 0.5
# Refitting on each half of the views (alternate views, first and second half)
# must land within this fraction of the focal length found from all of them.
MAX_FOCAL_SPREAD = 0.05
# Views that must show the board tilted this much from face-on, and how many.
MIN_TILT_DEG = 30.0
MIN_TILTED_VIEWS = 3
# Fewer board views than this cannot pin the lens down.
MIN_VIEWS = 10
# A view whose corners moved less than this, on average, from the last kept view adds nothing.
MIN_SHIFT_PX = 10.0
# Radial k1, k2 and tangential p1, p2; k3 is held at 0, since it overfits a few dozen views.
FLAGS = cv2.CALIB_FIX_K3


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


@dataclass(frozen=True)
class Checks:
    """How far a calibration can be trusted beyond its reprojection error: the
    focal length's spread when refitted on halves of the views (a fraction of
    the focal length), how many views show the board tilted MIN_TILT_DEG or
    more, and the most it is tilted in any view, in degrees."""

    focal_spread: float
    tilted_views: int
    max_tilt_deg: float


@dataclass(frozen=True)
class Calibration:
    """A camera model and the checks on it."""

    model: CameraModel
    checks: Checks

    def problems(self) -> list[str]:
        """Why the model cannot be trusted, one line each; empty when it can."""
        found = []
        if self.model.rms_px >= GOOD_RMS_PX:
            found.append(
                f"the reprojection error is {self.model.rms_px:.2f} px, not under {GOOD_RMS_PX} px"
            )
        if self.checks.focal_spread > MAX_FOCAL_SPREAD:
            found.append(
                f"the focal length moves {self.checks.focal_spread:.0%} between halves of the "
                f"views, more than {MAX_FOCAL_SPREAD:.0%}, so the views do not pin it down"
            )
        if self.checks.tilted_views < MIN_TILTED_VIEWS:
            found.append(
                f"the board is tilted {MIN_TILT_DEG:.0f} degrees or more in only "
                f"{self.checks.tilted_views} views (the most is {self.checks.max_tilt_deg:.0f}), "
                f"and {MIN_TILTED_VIEWS} are needed"
            )
        return found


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
    when fewer than MIN_VIEWS views were found or the frames differ in size.
    The model is not checked; calibrate_checked also says whether to trust it."""
    return calibrate_checked(frames, pattern, square_mm, every, max_views).model


def calibrate_checked(
    frames: Iterable[Frame],
    pattern: Pattern,
    square_mm: float,
    every: int = 1,
    max_views: int = 40,
) -> Calibration:
    """As calibrate, with the checks that say whether the model can be trusted."""
    kept: list[np.ndarray] = []
    size: tuple[int, int] | None = None
    read = 0
    for frame in frames:
        read += 1
        if (read - 1) % every:
            continue
        bgr = frame.bgr()
        size = size or size_of(bgr)
        if size_of(bgr) != size:
            raise CalibrationError(
                f"frame {frame.index} is {describe_size(size_of(bgr))}, "
                f"not {describe_size(size)} as before"
            )
        corners = find_corners(bgr, pattern)
        if corners is not None and not _near_duplicate(corners, kept):
            kept.append(corners)
    if size is None or len(kept) < MIN_VIEWS:
        raise CalibrationError(
            f"found the {pattern[0]}x{pattern[1]} board in only {len(kept)} usable views "
            f"of {read} frames, and {MIN_VIEWS} are needed: film it again from more angles"
        )
    views = _spread(kept, max_views)
    model, rotations = _fit(views, size, pattern, square_mm)
    return Calibration(model, _check(views, rotations, model, size, pattern, square_mm))


def _check(
    views: list[np.ndarray],
    rotations: list[np.ndarray],
    model: CameraModel,
    size: tuple[int, int],
    pattern: Pattern,
    square_mm: float,
) -> Checks:
    """Refits on alternate views and on each half of the clip, and measures
    each view's tilt: the angle between the board's normal and the camera's axis."""
    focal = _focal(model)
    halves = [views[0::2], views[1::2], views[: len(views) // 2], views[len(views) // 2 :]]
    spread = max(abs(_focal(_fit(half, size, pattern, square_mm)[0]) - focal) for half in halves)
    tilts = [float(np.degrees(np.arccos(abs(cv2.Rodrigues(r)[0][2, 2])))) for r in rotations]
    return Checks(
        spread / focal, sum(tilt >= MIN_TILT_DEG for tilt in tilts), max(tilts, default=0.0)
    )


def _focal(model: CameraModel) -> float:
    """The mean of a model's fx and fy, in pixels."""
    return (model.camera_matrix[0][0] + model.camera_matrix[1][1]) / 2


def _spread(views: list[np.ndarray], count: int) -> list[np.ndarray]:
    """Up to count views, evenly spaced from the first to the last."""
    picks = np.unique(np.linspace(0, len(views) - 1, min(count, len(views))).round().astype(int))
    return [views[i] for i in picks]


def _near_duplicate(corners: np.ndarray, kept: list[np.ndarray]) -> bool:
    """Whether the corners moved less than MIN_SHIFT_PX on average from the last kept view."""
    return bool(kept) and float(np.linalg.norm(corners - kept[-1], axis=-1).mean()) < MIN_SHIFT_PX


def _fit(
    views: list[np.ndarray], size: tuple[int, int], pattern: Pattern, square_mm: float
) -> tuple[CameraModel, list[np.ndarray]]:
    """Runs OpenCV's calibration on the corners of the kept views: the model,
    and each view's board rotation."""
    board = np.zeros((pattern[0] * pattern[1], 3), np.float32)
    board[:, :2] = np.mgrid[0 : pattern[0], 0 : pattern[1]].T.reshape(-1, 2) * square_mm
    rms, matrix, distortion, rotations, _ = cv2.calibrateCamera(
        [board] * len(views), views, size, None, None, flags=FLAGS
    )
    model = CameraModel(
        size[0],
        size[1],
        tuple(tuple(float(value) for value in row) for row in matrix),
        tuple(float(value) for value in distortion.ravel()),
        float(rms),
        len(views),
        pattern,
        float(square_mm),
    )
    return model, list(rotations)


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
    """Calibrates from a clip and writes the model: 0 when it passes every
    check, or 1 with why in the log, writing nothing, when it fails one or
    cannot be done."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    seen = 0

    def counted() -> Iterator[Frame]:
        nonlocal seen
        for frame in read_recording(args.file):
            seen += 1
            yield frame

    try:
        result = calibrate_checked(counted(), args.pattern, args.square_mm, every=args.every)
    except (CalibrationError, RecordingError, av.error.FFmpegError, OSError) as error:
        log.error("%s", error)
        return 1
    model, checks = result.model, result.checks
    summary = (
        f"calibrated from {model.views} views of {seen} frames, "
        f"rms reprojection error {model.rms_px:.2f} px, "
        f"focal length {_focal(model):.0f} px (moves {checks.focal_spread:.1%} across halves), "
        f"board tilted {MIN_TILT_DEG:.0f} degrees or more in {checks.tilted_views} views "
        f"(most {checks.max_tilt_deg:.0f})"
    )
    problems = result.problems()
    if problems:
        print(summary)
        for problem in problems:
            log.error("%s", problem)
        log.error("wrote nothing: film the board again, as drone/camera/filming.md says")
        return 1
    try:
        model.save(args.out)
    except OSError as error:
        log.error("%s", error)
        return 1
    print(f"{summary}, wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
