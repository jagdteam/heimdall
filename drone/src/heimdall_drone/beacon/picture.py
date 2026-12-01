"""The step shared by the live and the offline beacon finder: a video frame,
shrunk, searched for the beacon, with the answer turned back to full-frame
pixels."""

from dataclasses import dataclass

import numpy as np

from heimdall_drone.beacon.finder import Beacon, BeaconFinder
from heimdall_drone.frames import Frame

# Frames are searched at this longer side: half the Tello's 960 x 720, which
# keeps a blink fit well inside a frame's 33 ms. From about 2 m the two LEDs
# merge into one blob here, which is fine: the finder uses the board's size.
WORK_SIDE = 480


@dataclass(frozen=True)
class Look:
    """One frame searched: the shrunk picture, the answer on it (shrunk
    pixels), and the same answer in full-frame pixels."""

    image: np.ndarray
    small: Beacon
    full: Beacon


def look(finder: BeaconFinder, frame: Frame) -> Look:
    """Shrinks frame to WORK_SIDE, gives it to finder with its time in ms, and
    returns what was found."""
    image = frame.bgr(max_side=WORK_SIDE)
    small = finder.update(round(frame.time_s * 1000), image)
    return Look(image, small, small.scaled(frame.width / image.shape[1]))
