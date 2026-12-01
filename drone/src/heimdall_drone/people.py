"""The people count: YOLO finds the people in each frame and ByteTrack
follows each one from frame to frame, both through Ultralytics, run natively so
they can use the Mac's GPU (decision 0007). In this repo "track" means only the
TAK map's term (CONTRIBUTING.md), so the code here says find and follow."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import torch
from ultralytics import YOLO
from ultralytics.utils.events import events

from heimdall_drone.frames import Frame

# Ultralytics sends anonymous usage reports online by default. Turned off for
# this run only; the user's own Ultralytics settings are left as they are.
events.enabled = False

# drone/models/, where the model weights are downloaded on first use; git ignores it.
MODELS = Path(__file__).resolve().parents[2] / "models"
# The default model. On the 2026-11-24 people clips (two people, 2,212 frames),
# YOLO26s counted exactly 2 in 93% of frames and a person too many in 2%, against
# 89% and 5% for YOLOv8s and 87% and 12% for YOLO11s, at 12 to 14 ms a frame for
# all three on an M-series GPU. An extra person is the worse mistake on screen.
DEFAULT_WEIGHTS = MODELS / "yolo26s.pt"
# YOLO's class number for a person, in the COCO classes it was trained on.
PERSON = 0
# Frames are shrunk to this longer side before counting: the Tello's 960 x 720,
# so a phone's 4K clip runs as fast and looks as much like the drone's view as it can.
MAX_SIDE = 960


@dataclass(frozen=True)
class Person:
    """One person in one frame: the number ByteTrack gives them, which stays
    with them from frame to frame, how sure YOLO is (0 to 1), and their box in
    pixels (left, top, right, bottom)."""

    number: int
    confidence: float
    box: tuple[float, float, float, float]


class Finder(Protocol):
    """Anything that gives the people in a frame, as PeopleFinder does."""

    def people(self, frame: Frame) -> list[Person]:
        """The people in frame."""


class PeopleFinder:
    """YOLO and ByteTrack on one stream of frames. It remembers who it has
    seen, so a person YOLO misses for a frame keeps their number; use a new one
    for each clip or flight."""

    def __init__(self, weights: Path = DEFAULT_WEIGHTS) -> None:
        """Loads the model from weights. Ultralytics downloads its own models
        (such as yolo26s.pt) there the first time."""
        weights.parent.mkdir(parents=True, exist_ok=True)
        self._model = YOLO(str(weights))
        # The Mac's GPU when there is one, as decision 0007 runs YOLO natively for it.
        self._device = "mps" if torch.backends.mps.is_available() else "cpu"

    def people(self, frame: Frame) -> list[Person]:
        """The people in frame that ByteTrack follows. ByteTrack's own
        thresholds (bytetrack.yaml) decide who counts, so one weak detection
        neither adds a person nor drops one it already follows."""
        result = self._model.track(
            frame.bgr(MAX_SIDE),
            persist=True,
            classes=[PERSON],
            tracker="bytetrack.yaml",
            device=self._device,
            verbose=False,
        )[0]
        boxes = result.boxes
        # No one followed in this frame.
        if boxes is None or boxes.id is None:
            return []
        rows = zip(boxes.id.tolist(), boxes.conf.tolist(), boxes.xyxy.tolist(), strict=True)
        return [Person(int(number), float(conf), tuple(box)) for number, conf, box in rows]


@dataclass(frozen=True)
class ClipCount:
    """A clip's people count: the count held for the most frames, the share of
    frames it was held for (0 to 1), and how many frames there were."""

    people: int
    share: float
    frames: int


def clip_count(counts: list[int]) -> ClipCount:
    """The count held for the most frames of a clip, given each frame's count.
    A tie goes to the lower count, so a clip's count is never inflated. Raises
    ValueError with no frames."""
    if not counts:
        raise ValueError("no frames to count")
    held = Counter(counts)
    people = min(held, key=lambda count: (-held[count], count))
    return ClipCount(people, held[people] / len(counts), len(counts))


def count_clip(frames: Iterable[Frame], finder: Finder) -> ClipCount:
    """Counts the people in every frame with finder and gives the clip's count."""
    return clip_count([len(finder.people(frame)) for frame in frames])
