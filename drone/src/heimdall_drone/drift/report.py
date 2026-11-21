"""python -m heimdall_drone.drift.report: reads a recorded flight's log and MP4
and writes a per-hover report with tilt, speed, acceleration and the front
camera's drift side by side (text, one CSV and one chart per hover)."""

import argparse
import logging
import sys
from pathlib import Path

from heimdall_drone.drift.camera_turn import CameraTurn
from heimdall_drone.drift.direct_scale import direct_scales
from heimdall_drone.drift.flight_log import FlightLog, FlightLogError, Stretch, line_seconds
from heimdall_drone.drift.hover_camera import px_per_degree
from heimdall_drone.drift.hover_stats import GroundBias, StatePackets, ground_bias
from heimdall_drone.drift.live_csv import LiveRow, read_live
from heimdall_drone.drift.report_files import build_table, write_csv, write_png
from heimdall_drone.drift.report_text import (
    camera_lines,
    data_checks,
    hover_header,
    live_line,
    state_lines,
)
from heimdall_drone.drift.report_windows import HoverWindows, hover_windows, rc_nonzero_inside
from heimdall_drone.drift.shift_series import ShiftSeries
from heimdall_drone.recording import RecordingError

log = logging.getLogger("heimdall_drone.drift")

# Said once when matplotlib is missing and so no chart can be drawn.
NO_CHARTS = (
    'charts skipped: matplotlib is not installed; install it with: pip install -e ".[report]"'
)


class Flight:
    """Everything the report reads once for a flight: the log, its state
    packets, the picture series, the ground bias, the live rows, and the marks."""

    def __init__(self, flight: FlightLog, series: ShiftSeries, live: list[LiveRow] | None):
        """Reads the numbers every hover needs."""
        self.flight, self.series, self.live = flight, series, live
        self.packets = StatePackets.from_lines(flight.lines)
        self.marks_s = [line_seconds(x) for x in flight.lines if x["type"] == "mark"]
        self.px_per_deg = px_per_degree(series)
        self.bias = self._bias()
        self.charts_skipped = False
        self.direct_scales: list[float] = []  # One per hover, set by build_report.

    def _bias(self) -> GroundBias:
        """The ground bias, from before takeoff when the log has a takeoff."""
        try:
            before = self.flight.before_takeoff()
        except FlightLogError:
            before = None
        return ground_bias(self.packets, before)


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line; argparse exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone.drift.report",
        description="Report each hover of a recorded flight: tilt, speed, acceleration "
        "and the front camera's drift side by side.",
    )
    parser.add_argument("log", type=Path, help="the flight's Gjallarhorn log (.jsonl)")
    parser.add_argument("video", type=Path, help="the flight's recorded video (.mp4)")
    parser.add_argument("--out", type=Path, required=True, help="folder for the report files")
    parser.add_argument("--live", type=Path, help="the live tracker's recorded CSV")
    parser.add_argument("--wall-cm", type=float, help="tape-measured distance to the wall, in cm")
    parser.add_argument("--min-hover", type=float, default=10.0, help="shortest hover, seconds")
    return parser.parse_args(argv)


def hover_report(number: int, window: Stretch, ctx: Flight, args: argparse.Namespace) -> list[str]:
    """One hover's report block; also writes its CSV and chart into args.out."""
    hover = ctx.packets.between(window.start_s, window.end_s)
    shift = ctx.series.between(window.start_s, window.end_s)
    lines = hover_header(number, window, rc_nonzero_inside(ctx.flight, window))
    lines += state_lines(hover, ctx.bias)
    direct = ctx.direct_scales[number - 1]
    lines += camera_lines(shift, CameraTurn(), args.wall_cm, ctx.px_per_deg, direct)
    if ctx.live is not None:
        lines.append(live_line(ctx.live, window, shift))
    table = build_table(ctx.packets, ctx.series, window, ctx.marks_s)
    write_csv(args.out / f"hover-{number}.csv", table)
    try:
        write_png(args.out / f"hover-{number}.png", table, f"hover {number}")
    except ImportError:
        ctx.charts_skipped = True
    return lines


def build_report(ctx: Flight, windows: HoverWindows, args: argparse.Namespace) -> list[str]:
    """Every line of the report, writing each hover's CSV and chart on the way."""
    lines = data_checks(ctx.flight, ctx.packets, ctx.series, windows.mark_count)
    lines.append(f"hover windows from {windows.source}, {args.min_hover:g} s or longer")
    if windows.note:
        lines.append(f"  NOTE: {windows.note}")
    ctx.direct_scales = direct_scales(ctx.series, args.video, windows.stretches)
    for number, window in enumerate(windows.stretches, start=1):
        lines += hover_report(number, window, ctx, args)
    if not windows.stretches:
        lines.append(f"no hovers of {args.min_hover:g} s or more")
    if ctx.charts_skipped:
        lines.append(NO_CHARTS)
    return lines


def main(argv: list[str]) -> int:
    """Reads the flight, prints the report and writes it to --out. Returns 0,
    or 1 with the reason on stderr when a file cannot be used."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    try:
        flight = FlightLog.from_path(args.log)
        series = ShiftSeries.from_recording(flight, args.video)
        if len(series) == 0:
            raise RecordingError(f"{args.video}: fewer than 2 frames")
        live = read_live(args.live) if args.live else None
        args.out.mkdir(parents=True, exist_ok=True)
        ctx = Flight(flight, series, live)
        text = "\n".join(build_report(ctx, hover_windows(flight, args.min_hover), args))
        (args.out / "report.md").write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0
    except (FlightLogError, RecordingError, OSError, ValueError) as error:
        log.error("%s", error)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
