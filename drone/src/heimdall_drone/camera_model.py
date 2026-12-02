"""A calibrated camera as a file: the model a calibration finds (image size,
camera matrix, distortion, the board it came from), saved as JSON
(drone/camera/README.md), and the undistorter that straightens frames with it."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import cv2
import numpy as np

# The inner corners of the board, columns by rows: a board of 10 x 7 squares has 9 x 6.
Pattern = tuple[int, int]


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


def size_of(bgr: np.ndarray) -> tuple[int, int]:
    """An image's width and height."""
    return bgr.shape[1], bgr.shape[0]


def describe_size(size: tuple[int, int]) -> str:
    """A size as WIDTHxHEIGHT."""
    return f"{size[0]}x{size[1]}"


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
        if size_of(bgr) != self._size:
            raise CalibrationError(
                f"the frame is {describe_size(size_of(bgr))} "
                f"but the model is for {describe_size(self._size)}"
            )
        return cv2.remap(bgr, *self._maps, cv2.INTER_LINEAR)
