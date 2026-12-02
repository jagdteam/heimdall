"""Tests for the people count: YOLO and ByteTrack count the people in view
in each frame, and a clip's count is the one held for most of its frames."""

import os
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image
from ultralytics.utils import ASSETS

from heimdall_drone.people import (
    DEFAULT_WEIGHTS,
    ClipCount,
    PeopleFinder,
    Person,
    clip_count,
    count_clip,
)
from heimdall_drone.recording import read_recording
from tests.samples import write_image_mp4

# Ultralytics' own photo of a street with 4 people in it, which ships with the package.
BUS_PHOTO = ASSETS / "bus.jpg"

# Tests that run the real model skip when its weights are not in drone/models/, so
# pytest never downloads them and passes offline.
needs_model = pytest.mark.skipif(
    not DEFAULT_WEIGHTS.exists(),
    reason=f"drone/models/{DEFAULT_WEIGHTS.name} is missing; "
    "run heimdall_drone.clips once online to fetch it",
)


def test_the_default_model_is_yolo26s():
    """YOLO26s counted the two people of the 2026-11-24 people clips right
    in more frames than YOLOv8s or YOLO11s, and invented a person least."""
    assert DEFAULT_WEIGHTS.name == "yolo26s.pt"


class ScriptedFinder:
    """Stands in for PeopleFinder: gives each frame the next number of people
    from a script, so the counting is tested without the model."""

    def __init__(self, counts: list[int]) -> None:
        """Keeps the number of people to give for each frame in turn."""
        self._counts = iter(counts)

    def people(self, frame: object) -> list[Person]:
        """The next scripted number of made-up people."""
        return [Person(number, 0.9, (0.0, 0.0, 1.0, 1.0)) for number in range(next(self._counts))]


def test_a_clips_count_is_the_one_held_longest():
    """3 people in most frames, with a frame or two missing or adding one, counts as 3."""
    assert clip_count([3, 3, 2, 3, 4, 3]) == ClipCount(people=3, share=4 / 6, frames=6)


def test_a_tie_goes_to_the_lower_count():
    """With two counts held equally long, the lower one wins, so a count is never inflated."""
    assert clip_count([2, 3, 2, 3]).people == 2


def test_a_clip_with_no_frames_is_refused():
    """With no frames there is no count to give."""
    with pytest.raises(ValueError, match="no frames"):
        clip_count([])


def test_count_clip_asks_the_finder_about_every_frame():
    """count_clip counts each frame with the finder and gives the clip's count."""
    assert count_clip(range(5), ScriptedFinder([1, 2, 2, 2, 0])).people == 2


@needs_model
def test_the_real_model_counts_the_4_people_in_ultralytics_bus_photo(tmp_path):
    """The default model with ByteTrack, on 10 frames of the bus photo as a
    clip, counts 4 people. Skipped when the model's weights are missing."""
    photo = np.asarray(Image.open(BUS_PHOTO).convert("RGB"))
    clip = write_image_mp4(tmp_path / "bus.mp4", photo, 10)
    finder = PeopleFinder(DEFAULT_WEIGHTS)
    assert count_clip(read_recording(clip), finder) == ClipCount(people=4, share=1.0, frames=10)


def test_loading_the_people_count_turns_off_ultralytics_usage_reports():
    """Ultralytics reports usage online by default, though never under pytest,
    so this runs in a plain Python: once heimdall_drone.people is loaded, the
    reports are off for that run, and the user's Ultralytics settings are not
    changed."""
    script = (
        "from ultralytics.utils import SETTINGS\n"
        "from ultralytics.utils.events import events\n"
        "before, sync_before = events.enabled, SETTINGS['sync']\n"
        "import heimdall_drone.people\n"
        "print(before, events.enabled, sync_before, SETTINGS['sync'])\n"
    )
    env = {name: value for name, value in os.environ.items() if name != "PYTEST_CURRENT_TEST"}
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, env=env, check=True
    )
    on_before, on_after, sync_before, sync_after = result.stdout.split()
    if on_before == "False":
        pytest.skip(
            "usage reports were already off here (offline or sync off), so this shows nothing"
        )
    assert on_after == "False"
    assert sync_after == sync_before
