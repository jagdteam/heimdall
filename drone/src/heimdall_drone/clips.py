"""The people count's check (decision 0007 step 3): the right count in at
least 9 of the 10 test clips on the team Drive. A manifest, clips.csv, sits in
the clips' folder and gives each clip and how many people are in it.

    python -m heimdall_drone.clips --clips <folder>/clips.csv
    python -m heimdall_drone.clips --file <clip>
"""

import argparse
import csv
import logging
import math
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from heimdall_drone.people import DEFAULT_WEIGHTS, ClipCount, PersonTracker, Tracker, count_clip
from heimdall_drone.recording import RecordingError, read_recording

log = logging.getLogger("heimdall_drone.clips")

# The share of clips that must be counted right: 9 in 10 (decision 0007).
NEEDED_SHARE = 0.9


class ClipsError(Exception):
    """A manifest that cannot be used: missing, with the wrong header, or a bad line."""


@dataclass(frozen=True)
class LabeledClip:
    """One test clip and how many people are in view in it."""

    path: Path
    people: int


def read_manifest(path: Path) -> list[LabeledClip]:
    """The clips the manifest at path lists, each path taken from the
    manifest's own folder. Raises ClipsError, saying where, on anything wrong."""
    try:
        text = path.read_text()
    except OSError as error:
        raise ClipsError(f"{path}: cannot read it: {error}") from error
    rows = csv.DictReader(text.splitlines())
    if rows.fieldnames != ["clip", "people"]:
        raise ClipsError(f"{path}: the first line must be clip,people")
    clips = [_clip(path, line, row) for line, row in enumerate(rows, start=2)]
    if not clips:
        raise ClipsError(f"{path}: lists no clips")
    return clips


def _clip(manifest: Path, line: int, row: dict[str, str]) -> LabeledClip:
    """One manifest line as a clip, or ClipsError naming the line."""
    name, people = (row.get("clip") or "").strip(), (row.get("people") or "").strip()
    if not name or not people.isdigit():
        raise ClipsError(f"{manifest} line {line}: needs a clip name and a count of 0 or more")
    return LabeledClip(manifest.parent / name, int(people))


def needed(clips: int) -> int:
    """How many of clips must be counted right: 9 in 10, rounded up."""
    return math.ceil(clips * NEEDED_SHARE - 1e-9)


def describe(count: ClipCount) -> str:
    """How long a clip's count was held, as in (3 in 92% of 300 frames)."""
    return f"({count.people} in {count.share:.0%} of {count.frames} frames)"


def check_clips(
    clips: list[LabeledClip], new_tracker: Callable[[], Tracker]
) -> tuple[list[str], bool]:
    """Counts each clip with a fresh tracker from new_tracker. Returns one line
    per clip and a last line with the result, and whether it passed."""
    lines, right = [], 0
    for clip in clips:
        count = count_clip(read_recording(clip.path), new_tracker())
        verdict = "right" if count.people == clip.people else "wrong"
        right += verdict == "right"
        lines.append(
            f"{clip.path.name}: counted {count.people}, expected {clip.people}, "
            f"{verdict} {describe(count)}"
        )
    passed = right >= needed(len(clips))
    result = "pass" if passed else "fail"
    lines.append(f"{right} of {len(clips)} clips right, {needed(len(clips))} needed: {result}")
    return lines, passed


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line; argparse exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone.clips",
        description="Count the people in test clips with YOLOv8 and ByteTrack.",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--clips", type=Path, help="a clips.csv manifest: check every clip in it")
    source.add_argument("--file", type=Path, help="one clip: print its count")
    parser.add_argument(
        "--weights", type=Path, default=DEFAULT_WEIGHTS, help=f"default {DEFAULT_WEIGHTS.name}"
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Checks a manifest's clips or counts one clip. Returns 0, or 1 when the
    check fails or a clip or manifest cannot be read, with why on stderr."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    try:
        if args.file is not None:
            count = count_clip(read_recording(args.file), PersonTracker(args.weights))
            print(f"{args.file.name}: counted {count.people} {describe(count)}")
            return 0
        lines, passed = check_clips(read_manifest(args.clips), lambda: PersonTracker(args.weights))
        print("\n".join(lines))
        return 0 if passed else 1
    except (ClipsError, RecordingError, ValueError) as error:
        log.error("%s", error)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
