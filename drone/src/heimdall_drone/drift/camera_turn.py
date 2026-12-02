"""How far a turn slides the Tello's picture, so the drift tracker can take
turns out and keep only sideways drift."""

from dataclasses import dataclass

import numpy as np

# Measured by this tracker on flight-20261116-145134 (5 min, 2026-11-16): over
# 73 one-second windows that turned 5 degrees or more, the picture slid -14.6 px
# per degree of yaw in the state packet, correlation -0.96. It matches a 960 px
# wide view about 60 degrees across. The camera calibration (HMDL-47) will pin it down.
PX_PER_YAW_DEG = -14.6
# Windows turning less than this are mostly drift, so the fit leaves them out.
MIN_TURN_DEG = 5.0


@dataclass(frozen=True)
class CameraTurn:
    """The camera's slide per degree of turn. Yaw counts up on a right turn,
    and a right turn slides the scene left, so px_per_deg is below 0."""

    px_per_deg: float = PX_PER_YAW_DEG

    def turn_px(self, yaw_change_deg: float) -> float:
        """How far a turn of yaw_change_deg slides the picture across, in pixels."""
        return self.px_per_deg * yaw_change_deg

    def drift_px(self, dx: float, yaw_change_deg: float) -> float:
        """The part of a sideways slide dx that the turn does not explain: the drift."""
        return dx - self.turn_px(yaw_change_deg)

    @staticmethod
    def fit(slide_px: np.ndarray, yaw_change_deg: np.ndarray) -> "TurnFit":
        """Fits px_per_deg from windows of a flight, each with its sideways
        slide and yaw change, using only those turning MIN_TURN_DEG or more.
        A close fit (correlation near -1) also shows the logged yaw follows the
        camera's real turns. Raises ValueError when fewer than 3 windows turned
        that far."""
        turning = np.abs(yaw_change_deg) >= MIN_TURN_DEG
        if turning.sum() < 3:
            raise ValueError(f"fewer than 3 windows turned {MIN_TURN_DEG:g} degrees or more")
        slope, _ = np.polyfit(yaw_change_deg[turning], slide_px[turning], 1)
        correlation = np.corrcoef(yaw_change_deg[turning], slide_px[turning])[0, 1]
        return TurnFit(CameraTurn(float(slope)), float(correlation), int(turning.sum()))


@dataclass(frozen=True)
class TurnFit:
    """A CameraTurn fitted from a flight, how well the slide followed the yaw
    (correlation, -1 to 1), and how many windows it was fitted from."""

    turn: CameraTurn
    correlation: float
    windows: int
