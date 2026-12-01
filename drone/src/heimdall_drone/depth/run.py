"""Runs the depth model and the keep-out signal over a recorded flight, off the
drone, and reports what they saw (HMDL-94, decision 0007 steps 4 and 7):
how fast the model ran, the nearest thing in view over the clip, every time
the signal changed and why, with the suggested turn, and, with the flight's
Gjallarhorn log, when the drone was under 0.5 m above the floor.

Usage, from drone/:
  python -m heimdall_drone.depth.run clip.mp4 [--every N] [--model small|base]
      [--log flight.jsonl] [--video out.mp4] [--pictures out/]

--video writes every frame's picture (camera with warning colours beside the
top-down map) as an MP4; --pictures saves one at every change and every 5 s.
No person boxes here yet, so people get the 1 m rule, not 2 m.
"""

import argparse
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np
from PIL import Image

from heimdall_drone.depth.heights import Heights
from heimdall_drone.depth.keepout import KeepOut, KeepOutSignal, Settings, climb_needed_m
from heimdall_drone.depth.video_out import VideoWriter
from heimdall_drone.depth.views import height_text, side_by_side, turn_text
from heimdall_drone.frames import Frame
from heimdall_drone.recording import read_recording

# A picture every this many seconds of clip, as well as at every change.
SAVE_EVERY_S = 5
COLOURS = {KeepOut.UNKNOWN: "gray", KeepOut.CLEAR: "lime", KeepOut.KEEP_OUT: "red"}


class Depths(Protocol):
    """Anything that turns a picture into a depth map in metres, timing itself."""

    timings_s: list[float]

    def depth(self, image: Image.Image) -> np.ndarray:
        """The picture's depth map, rows x columns of metres."""
        ...


@dataclass
class Outputs:
    """Where a run writes what it shows, each optional."""

    video: VideoWriter | None = None
    pictures: Path | None = None


@dataclass
class Report:
    """What a run saw: the nearest thing in view per frame (NaN when
    unreadable), each change of the signal, and the frames too near the floor."""

    frames: int = 0
    last_s: float = 0.0
    nearest_m: list[float] = field(default_factory=list)
    changes: list[tuple[float, KeepOut, str | None, float | None, str]] = field(
        default_factory=list
    )
    too_low: list[tuple[float, int]] = field(default_factory=list)


def every_nth(frames: Iterable[Frame], every: int) -> Iterable[Frame]:
    """Every Nth frame, from the first."""
    return (frame for frame in frames if frame.index % every == 0)


def label_for(seconds: float, state: KeepOut, signal: KeepOutSignal, reading) -> str:
    """The status line over one frame's picture."""
    nearest = "unreadable" if reading.object_m is None else f"{reading.object_m:.2f} m"
    label = f"t={seconds:5.1f}s  nearest in view {nearest}  {state.upper()}"
    if reading.collapsed:
        return label + "  (model collapsed: frame skipped)"
    return label + (f"  ({signal.reason()})" if signal.reason() else "")


def run(frames: Iterable[Frame], model: Depths, heights: Heights, outputs: Outputs) -> Report:
    """Feeds each frame's depth map to a fresh keep-out signal, writes each
    frame's picture to the outputs, and returns what it saw."""
    settings, report = Settings(), Report()
    signal, last_state, last_saved_s = KeepOutSignal(settings), None, -SAVE_EVERY_S
    for frame in frames:
        image = Image.fromarray(np.ascontiguousarray(frame.bgr()[:, :, ::-1]))
        depth, at_ms = model.depth(image), round(frame.time_s * 1000)
        reading = signal.take(depth, (), at_ms)
        state, turn, tof_cm = signal.state(at_ms), signal.turn(), heights.at(at_ms)
        report.frames, report.last_s = report.frames + 1, frame.time_s
        report.nearest_m.append(np.nan if reading.object_m is None else reading.object_m)
        if state != last_state:
            report.changes.append(
                (frame.time_s, state, signal.reason(), reading.object_m, turn_text(turn))
            )
        climb = climb_needed_m(tof_cm, settings)
        if climb is not None:
            report.too_low.append((frame.time_s, tof_cm))
        if outputs.video or outputs.pictures:
            label = (label_for(frame.time_s, state, signal, reading), COLOURS[state])
            shown = side_by_side(
                image, depth, settings, label, (state, reading, turn), height_text(tof_cm, climb)
            )
            if outputs.video:
                outputs.video.add(shown)
            if outputs.pictures and (
                state != last_state or frame.time_s - last_saved_s >= SAVE_EVERY_S
            ):
                shown.save(outputs.pictures / f"frame-{frame.index:05d}.png")
                last_saved_s = frame.time_s
        last_state = state
    return report


def summary(report: Report, timings_s: list[float], with_log: bool) -> list[str]:
    """The run's report as lines of text."""
    steady = timings_s[1:] or timings_s  # the first call warms the model up
    nearest = np.array(report.nearest_m)
    good = nearest[np.isfinite(nearest)]
    lines = [f"{report.frames} frames over {report.last_s:.1f} s of clip"]
    if steady:
        mean = float(np.mean(steady))
        lines.append(f"model only: {1 / mean:.1f} fps (mean {mean * 1000:.0f} ms)")
    if good.size:
        lines.append(
            f"nearest in view (p5): min {good.min():.2f} m, median {np.median(good):.2f} m, "
            f"max {good.max():.2f} m; unreadable frames {int(np.isnan(nearest).sum())}"
        )
    lines.append("signal changes:")
    for seconds, state, reason, ahead, turn in report.changes:
        distance = "-" if ahead is None else f"{ahead:.2f} m"
        lines.append(
            f"  {seconds:5.1f} s  {state.upper():9s}  nearest {distance:>7s}  "
            f"{reason or '':22s}  {turn}"
        )
    if with_log:
        span = report.too_low and f", {report.too_low[0][0]:.1f} s to {report.too_low[-1][0]:.1f} s"
        lines.append(f"under 0.5 m above the floor: {len(report.too_low)} frames{span or ''}")
    return lines


def arguments(argv: list[str]) -> argparse.Namespace:
    """The command line, read."""
    parser = argparse.ArgumentParser(prog="python -m heimdall_drone.depth.run")
    parser.add_argument("clip", type=Path, help="a recorded flight (MP4)")
    parser.add_argument("--every", type=int, default=3, help="every Nth frame; 3 = 10 fps")
    parser.add_argument("--model", choices=("small", "base"), default="small")
    parser.add_argument("--log", type=Path, help="the flight's Gjallarhorn log (.jsonl)")
    parser.add_argument("--video", type=Path, help="write every frame's picture as an MP4")
    parser.add_argument("--pictures", type=Path, help="save pictures at each change and every 5 s")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """Runs the depth model and the keep-out signal over a clip and prints the report."""
    args = arguments(sys.argv[1:] if argv is None else argv)
    # Imported here so --help works, and the tests run, without loading PyTorch.
    from heimdall_drone.depth.model import BASE, SMALL, DepthModel

    model = DepthModel(BASE if args.model == "base" else SMALL)
    print(f"loaded the {args.model} model on {model.where}")
    if args.pictures:
        args.pictures.mkdir(parents=True, exist_ok=True)
    outputs = Outputs(
        VideoWriter(args.video, 30 // args.every) if args.video else None, args.pictures
    )
    heights = Heights(args.log)
    try:
        report = run(every_nth(read_recording(args.clip), args.every), model, heights, outputs)
    finally:
        if outputs.video:
            outputs.video.close()
    print("\n".join(summary(report, model.timings_s, args.log is not None)))


if __name__ == "__main__":
    main()
