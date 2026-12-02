"""python -m heimdall_drone.drift: reads a recorded flight's MP4 and its
Gjallarhorn log, and prints how far the picture drifted in each hover once
turns are taken out, with two checks: that the logged yaw follows the
camera's turns, and that the picture reads still while the drone sits still."""

import argparse
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from heimdall_drone.drift.camera_turn import MIN_TURN_DEG, CameraTurn
from heimdall_drone.drift.flight_log import FlightLog, FlightLogError, Stretch
from heimdall_drone.drift.shift_series import Shift, ShiftSeries
from heimdall_drone.recording import RecordingError

log = logging.getLogger("heimdall_drone.drift")

# The still check's window, the same length as the drift-hold plan's check
# (a still drone reads under 5 px per 5 s).
STILL_WINDOW_S = 5.0


def clock(seconds: float) -> str:
    """A time in seconds since 1970 as hours, minutes, and seconds in UTC, as
    Gjallarhorn's log writes its times."""
    return datetime.fromtimestamp(seconds, UTC).strftime("%H:%M:%S.%f")[:-3]


def unread_note(shift: Shift) -> str:
    """A note on frames that could not be followed, or nothing when every one was."""
    return (
        f" ({shift.unread} of {shift.frames} frames could not be followed)" if shift.unread else ""
    )


def turn_line(series: ShiftSeries) -> str:
    """Fits the picture's slide against the logged yaw over one-second windows,
    and says how well they agree."""
    windows = series.windows(series.times_s[0], series.times_s[-1], 1.0, 1.0)
    slide = np.array([w.dx for w in windows])
    yaw = np.array([w.yaw_change_deg for w in windows])
    try:
        fit = CameraTurn.fit(slide, yaw)
    except ValueError as error:
        return f"turn check: {error}, so it cannot be checked on this flight"
    return (
        f"turn check: {fit.windows} one-second windows turned {MIN_TURN_DEG:g} degrees or more; "
        f"the picture slid {fit.turn.px_per_deg:+.1f} px per degree of yaw "
        f"(correlation {fit.correlation:+.2f}); drift below uses {CameraTurn().px_per_deg:+.1f}"
    )


def still_line(series: ShiftSeries, still: Stretch) -> str:
    """How far the picture moved while the drone sat still before takeoff:
    the worst STILL_WINDOW_S window, or the whole stretch when it is shorter."""
    if still.duration_s <= 0:
        return "still check: no video before takeoff"
    windows = series.windows(still.start_s, still.end_s, STILL_WINDOW_S, 1.0)
    if not windows:
        shift = series.between(still.start_s, still.end_s)
        label = f"all {still.duration_s:.1f} s"
    else:
        shift = max(windows, key=lambda w: max(abs(w.dx), abs(w.dy)))
        label = f"worst {STILL_WINDOW_S:g} s of {still.duration_s:.1f} s"
    return (
        f"still before takeoff, {label}: picture moved dx {shift.dx:+.1f} px, "
        f"dy {shift.dy:+.1f} px{unread_note(shift)}"
    )


def hover_line(shift: Shift, turn: CameraTurn) -> str:
    """One hover's slide, turn, and drift in one line."""
    return (
        f"hover {clock(shift.start_s)} UTC, {shift.end_s - shift.start_s:.1f} s: "
        f"picture slid dx {shift.dx:+.1f} px, dy {shift.dy:+.1f} px; "
        f"yaw {shift.yaw_change_deg:+.1f} deg (turn {turn.turn_px(shift.yaw_change_deg):+.1f} px); "
        f"drift dx {shift.drift_dx(turn):+.1f} px, dy {shift.dy:+.1f} px{unread_note(shift)}"
    )


def report(flight: FlightLog, series: ShiftSeries) -> list[str]:
    """Every line the command prints for one flight."""
    unread = int(np.isnan(series.dx).sum())
    lines = [f"frames: {len(series)} after the first, {unread} could not be followed"]
    lines.append(turn_line(series))
    try:
        lines.append(still_line(series, flight.before_takeoff()))
    except FlightLogError as error:
        lines.append(f"still check: {error}")
    turn = CameraTurn()
    hovers = flight.hovers()
    lines += [hover_line(series.between(h.start_s, h.end_s), turn) for h in hovers]
    if not hovers:
        lines.append("no hovers of 4 s or more with the sticks at zero")
    return lines


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Reads the command line; argparse exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_drone.drift",
        description="Measure how far the Tello's picture drifted in each hover of a "
        "recorded flight, with turns taken out using the logged yaw.",
    )
    parser.add_argument("log", type=Path, help="the flight's Gjallarhorn log (.jsonl)")
    parser.add_argument("video", type=Path, help="the flight's recorded video (.mp4)")
    parser.add_argument("--frames", type=Path, help="also write every frame's shift to this CSV")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Reads the flight and prints its report. Returns 0, or 1 with the
    reason on stderr when the log or video cannot be used."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    try:
        flight = FlightLog.from_path(args.log)
        series = ShiftSeries.from_recording(flight, args.video)
        if len(series) == 0:
            raise RecordingError(f"{args.video}: fewer than 2 frames")
        print("\n".join(report(flight, series)))
        if args.frames is not None:
            series.write_csv(args.frames, CameraTurn())
        return 0
    except (FlightLogError, RecordingError, OSError) as error:
        log.error("%s", error)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
