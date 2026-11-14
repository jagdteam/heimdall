"""Tests for the clip check: a manifest names each test clip and how many
people are in it, and the check passes when at least 9 in 10 are counted right."""

import subprocess
import sys

import numpy as np
import pytest
from PIL import Image

from heimdall_drone.clips import ClipsError, LabeledClip, check_clips, needed, read_manifest
from heimdall_drone.people import Person
from tests.samples import write_image_mp4
from tests.test_people import BUS_PHOTO


class FixedTracker:
    """Stands in for PersonTracker: sees the same number of people in every frame."""

    def __init__(self, people: int) -> None:
        """Keeps how many people to see."""
        self._people = people

    def people(self, frame: object) -> list[Person]:
        """The same made-up people for every frame."""
        return [Person(track, 0.9, (0.0, 0.0, 1.0, 1.0)) for track in range(self._people)]


def write_manifest(folder, rows: str) -> object:
    """Writes clips.csv in folder with the clip,people header and rows, and returns its path."""
    manifest = folder / "clips.csv"
    manifest.write_text("clip,people\n" + rows)
    return manifest


def test_the_manifest_gives_each_clip_beside_it_and_its_people(tmp_path):
    """Clip paths are taken from the manifest's own folder, as the Drive folder holds both."""
    manifest = write_manifest(tmp_path, "kitchen.mp4,3\nhall/empty.mov,0\n")
    assert read_manifest(manifest) == [
        LabeledClip(tmp_path / "kitchen.mp4", 3),
        LabeledClip(tmp_path / "hall" / "empty.mov", 0),
    ]


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("clip,count\nkitchen.mp4,3\n", "clip,people"),
        ("clip,people\nkitchen.mp4,three\n", "line 2"),
        ("clip,people\nkitchen.mp4,-1\n", "line 2"),
        ("clip,people\n,3\n", "line 2"),
        ("clip,people\n", "no clips"),
    ],
)
def test_a_manifest_it_cannot_use_is_refused_with_where(tmp_path, text, reason):
    """A wrong header, a count that is not 0 or more, a missing clip name, or no
    clips at all is refused, saying where."""
    manifest = tmp_path / "clips.csv"
    manifest.write_text(text)
    with pytest.raises(ClipsError, match=reason):
        read_manifest(manifest)


def test_a_missing_manifest_says_which(tmp_path):
    """A manifest that is not there is refused with its name."""
    with pytest.raises(ClipsError, match="gone.csv"):
        read_manifest(tmp_path / "gone.csv")


@pytest.mark.parametrize(("clips", "right"), [(10, 9), (3, 3), (1, 1), (20, 18)])
def test_at_least_9_in_10_must_be_right(clips, right):
    """9 of the 10 test clips, and the same share, rounded up, of any other number."""
    assert needed(clips) == right


def test_the_check_says_how_each_clip_went_and_passes_at_9_in_10(tmp_path):
    """Each clip gets one line, and the last line says whether enough were right."""
    image = np.zeros((120, 160, 3), np.uint8)
    clips = [LabeledClip(write_image_mp4(tmp_path / f"{n}.mp4", image, 3), 2) for n in range(10)]
    clips[0] = LabeledClip(clips[0].path, 5)
    lines, passed = check_clips(clips, lambda: FixedTracker(2))
    assert lines[0] == "0.mp4: counted 2, expected 5, wrong (2 in 100% of 3 frames)"
    assert lines[1] == "1.mp4: counted 2, expected 2, right (2 in 100% of 3 frames)"
    assert lines[-1] == "9 of 10 clips right, 9 needed: pass"
    assert passed


def test_the_check_fails_below_9_in_10(tmp_path):
    """8 of 10 right is not enough."""
    image = np.zeros((120, 160, 3), np.uint8)
    clips = [LabeledClip(write_image_mp4(tmp_path / f"{n}.mp4", image, 2), 1) for n in range(10)]
    clips[0], clips[1] = LabeledClip(clips[0].path, 0), LabeledClip(clips[1].path, 0)
    lines, passed = check_clips(clips, lambda: FixedTracker(1))
    assert lines[-1] == "8 of 10 clips right, 9 needed: fail"
    assert not passed


def test_the_command_counts_a_clip_with_the_real_model(tmp_path):
    """python -m heimdall_drone.clips --file prints the clip's count."""
    photo = np.asarray(Image.open(BUS_PHOTO).convert("RGB"))
    clip = write_image_mp4(tmp_path / "bus.mp4", photo, 5)
    command = [sys.executable, "-m", "heimdall_drone.clips", "--file", str(clip)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 0, result.stderr
    # The last line: the first run also prints the model's download progress.
    assert result.stdout.strip().splitlines()[-1] == "bus.mp4: counted 4 (4 in 100% of 5 frames)"


def test_the_command_exits_1_when_the_check_fails(tmp_path):
    """A failed check exits 1, so a script can tell."""
    image = np.zeros((120, 160, 3), np.uint8)
    write_image_mp4(tmp_path / "empty.mp4", image, 2)
    manifest = write_manifest(tmp_path, "empty.mp4,3\n")
    command = [sys.executable, "-m", "heimdall_drone.clips", "--clips", str(manifest)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 1, result.stderr
    assert result.stdout.strip().splitlines()[-1] == "0 of 1 clips right, 1 needed: fail"
