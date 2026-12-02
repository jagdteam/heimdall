"""The checks a camera calibration must pass before it is trusted (decision
0007, step 2). A low reprojection error alone does not prove it: a board kept
nearly face-on fits almost any focal length, so the focal length must also hold
when refitted on half the views, with the board tilted enough in enough views."""

import math
from dataclasses import dataclass

from heimdall_drone.camera_model import CameraModel

# The ticket's bar: a calibration is good when its reprojection error is under this.
GOOD_RMS_PX = 0.5
# Refitting on each half of the views (alternate views, first and second half)
# must land within this fraction of the focal length found from all of them.
MAX_FOCAL_SPREAD = 0.05
# Views that must show the board tilted this much from face-on, and how many.
MIN_TILT_DEG = 30.0
MIN_TILTED_VIEWS = 3


@dataclass(frozen=True)
class Checks:
    """How far a calibration can be trusted beyond its reprojection error: the
    most the focal length moves from the full fit when refitted on half the
    views (a fraction of it; infinite when a half could not be fitted), how many
    views show the board tilted MIN_TILT_DEG or more, and the most it is tilted
    in any view, in degrees."""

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
        if math.isinf(self.checks.focal_spread):
            found.append(
                "OpenCV could not refit the camera on half the views, "
                "so the views do not pin the focal length down"
            )
        elif self.checks.focal_spread > MAX_FOCAL_SPREAD:
            found.append(
                f"the focal length moves {self.checks.focal_spread:.0%} from the full fit when "
                f"refitted on half the views, more than {MAX_FOCAL_SPREAD:.0%}, "
                "so the views do not pin it down"
            )
        if self.checks.tilted_views < MIN_TILTED_VIEWS:
            found.append(
                f"the board is tilted {MIN_TILT_DEG:.0f} degrees or more in only "
                f"{self.checks.tilted_views} views (the most is {self.checks.max_tilt_deg:.0f}), "
                f"and {MIN_TILTED_VIEWS} are needed"
            )
        return found
