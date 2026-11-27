"""The words of a flight report: the data checks at the top, and one block per
hover with tilt, speed, acceleration and the camera side by side."""

import math
from datetime import UTC, datetime

import numpy as np

from heimdall_drone.drift.camera_turn import CameraTurn
from heimdall_drone.drift.direct_scale import disagreement_note
from heimdall_drone.drift.flight_log import FlightLog, Stretch, line_seconds
from heimdall_drone.drift.hover_camera import forward_cm, sideways_cm
from heimdall_drone.drift.hover_stats import (
    GroundBias,
    StatePackets,
    accel_stats,
    speed_stats,
    tilt_stats,
)
from heimdall_drone.drift.live_csv import LiveRow, live_sum, percent_difference
from heimdall_drone.drift.report_windows import NUDGE_LIMIT, Nudges
from heimdall_drone.drift.shift_series import Shift, ShiftSeries

# A gap between state packets longer than this (the drone sends about 10 a second) is counted.
GAP_S = 0.25
# A camera slide smaller than this is compared with the live one in px, not percent.
SMALL_SLIDE_PX = 5.0
# The drift a Hold comparison reads: the first this many seconds of a window.
DRIFT_WINDOW_S = 10.0
# Hold on passes when its 10 s drift is at most this share of Hold off's.
PASS_RATIO = 0.25


def clock(seconds: float) -> str:
    """A time in seconds since 1970 as hours, minutes, and seconds in UTC."""
    return datetime.fromtimestamp(seconds, UTC).strftime("%H:%M:%S")


def rc_frames_per_second(lines: list[dict]) -> float | None:
    """The rc frames Gjallarhorn sent a second. It logs an rc event with count 1
    whenever the stick text changes and, once a second, one whose count is the
    unchanged frames since the last event, so every frame is counted once: the
    total is the sum of all counts, over the time from the first rc event to
    the last. None with under two events (or all at one instant)."""
    events = [line for line in lines if line["type"] == "rc" and "count" in line]
    if len(events) < 2:
        return None
    span = line_seconds(events[-1]) - line_seconds(events[0])
    return sum(event["count"] for event in events) / span if span > 0 else None


def data_checks(
    log: FlightLog, packets: StatePackets, series: ShiftSeries, mark_count: int
) -> list[str]:
    """The checks that say whether the recording can be trusted: state rate and
    gaps, video frames, first frame against video-start, marks, rc rate."""
    span = packets.t_s[-1] - packets.t_s[0] if len(packets) > 1 else 0.0
    rate = (len(packets) - 1) / span if span > 0 else 0.0
    gaps = np.diff(packets.t_s)
    gaps = gaps[gaps > GAP_S]
    longest = f" (longest {gaps.max():.2f} s)" if len(gaps) else ""
    rate_rc = rc_frames_per_second(log.lines)
    rc_rate = "n/a" if rate_rc is None else f"{rate_rc:.1f}"
    return [
        "data checks",
        f"  state packets: {rate:.1f} a second",
        f"  gaps over {GAP_S * 1000:.0f} ms: {len(gaps)}{longest}",
        f"  video frames: {len(series) + 1}, {int(np.isnan(series.dx).sum())} not followed",
        f"  {_first_frame_line(log)}",
        f"  marks found: {mark_count}",
        f"  rc frames a second: {rc_rate}",
    ]


def _first_frame_line(log: FlightLog) -> str:
    """When the video's first frame came, against the video-start line."""
    starts = [line_seconds(line) for line in log.lines if line["type"] == "video-start"]
    if not starts:
        return "first frame: no video-start line to compare with"
    return f"first frame {log.first_frame_s - starts[0]:.1f} s after video-start"


def percent(value: float) -> str:
    """A signed percent, or n/a when it is not a number."""
    return "n/a" if math.isnan(value) else f"{value:+.1f}%"


def state_lines(hover: StatePackets, bias: GroundBias) -> list[str]:
    """Height, turn, tilt, speed and acceleration of a hover from its state packets."""
    if len(hover) == 0:
        return ["  no state packets inside this hover"]
    tilt, speed, accel = tilt_stats(hover), speed_stats(hover), accel_stats(hover, bias)
    return [
        f"  height: tof mean {hover.tof.mean():.1f} cm, h {hover.h[0]} to {hover.h[-1]} cm",
        f"  turn: yaw {hover.yaw[0]} to {hover.yaw[-1]} deg",
        f"  tilt: pitch {tilt.pitches}, roll {tilt.rolls}, "
        f"{tilt.nonzero_share:.0%} of packets nonzero (whole degrees only)",
        f"  speed: {speed.nonzero_share:.0%} of packets with vgx or vgy nonzero, "
        f"max abs {speed.max_abs} (almost always 0 on this drone)",
        f"  accel: agx mean {accel.mean_x:+.1f} sd {accel.std_x:.1f}, "
        f"agy mean {accel.mean_y:+.1f} sd {accel.std_y:.1f} milli-g after the ground bias "
        f"({bias.x:+.1f}, {bias.y:+.1f}; {bias.source}); integrated "
        f"x {accel.position_x_m:+.2f} m, y {accel.position_y_m:+.2f} m "
        "(bias and noise, not position)",
    ]


def camera_lines(
    shift: Shift,
    turn: CameraTurn,
    wall_cm: float | None,
    px_per_deg: float,
    direct_scale: float = float("nan"),
) -> list[str]:
    """The camera's slide and scale over a hover, and cm if the wall is known.
    The scale is the product of 0.5 s steps, set beside direct_scale, measured
    between the hover's first and last frame (NaN when it could not be)."""
    length = shift.end_s - shift.start_s
    drift = shift.drift_dx(turn)
    unread = f", {shift.unread} of {shift.frames} frames not followed" if shift.unread else ""
    lines = [
        f"  camera: raw slide dx {shift.dx:+.1f} px, dy {shift.dy:+.1f} px; "
        f"drift dx {drift:+.1f} px after turn removal; "
        f"{math.hypot(drift, shift.dy) / length:.1f} px per second; "
        f"scale x{shift.scale:.3f} (start to end frame {_direct(direct_scale)})"
        f"{disagreement_note(shift.scale, direct_scale)}{unread}"
    ]
    if wall_cm is not None:
        lines.append(
            f"  camera cm (wall {wall_cm:g} cm, {px_per_deg:.1f} px per degree): "
            f"sideways {sideways_cm(drift, wall_cm, px_per_deg):+.1f} cm, "
            f"up/down {sideways_cm(shift.dy, wall_cm, px_per_deg):+.1f} cm, "
            f"forward/back {forward_cm(shift.scale, wall_cm):+.1f} cm "
            "(positive = toward the wall)"
        )
    return lines


def _direct(scale: float) -> str:
    """The direct scale as x1.234, or n/a when it could not be measured."""
    return "n/a" if math.isnan(scale) else f"x{scale:.3f}"


def _live_difference(live: float, camera: float) -> str:
    """How far the live slide is from the camera slide on one axis: a percent
    of the camera slide, or in pixels when that slide is under SMALL_SLIDE_PX
    (a percent of almost nothing swings wildly and says little)."""
    if abs(camera) < SMALL_SLIDE_PX:
        return f"{abs(live - camera):.1f} px off the camera slide"
    return f"{percent(percent_difference(live, camera))} vs the camera slide"


def live_line(rows: list[LiveRow], window: Stretch, shift: Shift) -> str:
    """The live tracker's slide over a hover and how it differs from the offline one."""
    total = live_sum(rows, window.start_s, window.end_s)
    dx_diff = _live_difference(total.dx, shift.dx)
    dy_diff = _live_difference(total.dy, shift.dy)
    return (
        f"  live tracker: {total.rows} rows, "
        f"dx {total.dx:+.1f} px ({dx_diff}), "
        f"dy {total.dy:+.1f} px ({dy_diff})"
    )


def hover_header(
    number: int, window: Stretch, flagged: bool, hold: bool | None = None, pilot: bool = False
) -> list[str]:
    """The block's first line, and a flag line when sticks moved inside the
    hover. hold is None when the log has no hold events (no label); else the
    line says Hold on or Hold off, and for Hold on only an rc value over
    NUDGE_LIMIT (pilot) is flagged, as Hold's own nudges are expected."""
    label = "" if hold is None else f" (Hold {'on' if hold else 'off'})"
    lines = [f"hover {number}{label}: {clock(window.start_s)} UTC, {window.duration_s:.1f} s"]
    if hold:
        if pilot:
            lines.append(
                f"  FLAG: pilot input inside this Hold-on window (rc value over {NUDGE_LIMIT})"
            )
    elif flagged:
        lines.append("  FLAG: a stick was off center inside this hover (nonzero rc)")
    return lines


def window_drift(shift: Shift, turn: CameraTurn) -> float:
    """The camera slide magnitude per second over a stretch, in px per second."""
    return math.hypot(shift.drift_dx(turn), shift.dy) / (shift.end_s - shift.start_s)


def drift_line(rate: float, seconds: float) -> str:
    """The drift over the first DRIFT_WINDOW_S of a window; a shorter window
    uses its own length and says so."""
    value = "n/a" if math.isnan(rate) else f"{rate:.1f} px per second"
    if seconds < DRIFT_WINDOW_S:
        return f"  drift over its {seconds:.1f} s (shorter than {DRIFT_WINDOW_S:g} s): {value}"
    return f"  drift over the first {DRIFT_WINDOW_S:g} s: {value}"


def nudge_lines(nudges: Nudges, seconds: float) -> list[str]:
    """The nudge summary of a Hold-on window."""
    why = nudges.why or "none (the log ended first)"
    return [
        f"  nudges: max |lr| {nudges.max_lr}, max |fb| {nudges.max_fb}, "
        f"{nudges.nonzero_share:.0%} of rc frames nonzero, "
        f"lr sign flips {nudges.lr_flips / seconds:.2f} a second, Hold off because: {why}"
    ]


def comparison_lines(off: list[float], on: list[float], flips_per_s: list[float]) -> list[str]:
    """The Hold comparison: the mean 10 s drift of the Hold-off and Hold-on
    windows, their ratio, and PASS when on is at most PASS_RATIO of off."""
    mean_off, mean_on = float(np.mean(off)), float(np.mean(on))
    ratio = mean_on / mean_off if mean_off > 0 else float("nan")
    verdict = "PASS" if ratio <= PASS_RATIO else "not yet"
    shown = "n/a" if math.isnan(ratio) else f"{ratio:.2f}"
    rocking = float(np.mean(flips_per_s))
    return [
        "Hold comparison (drift over the first 10 s of each window)",
        f"  Hold off: {mean_off:.1f} px per second over {len(off)} window(s)",
        f"  Hold on: {mean_on:.1f} px per second over {len(on)} window(s)",
        f"  ratio on/off: {shown} ({verdict}; PASS is {PASS_RATIO:g} or less)",
        f"  rocking hint: lr nudge flips sign {rocking:.2f} a second on average in Hold on",
    ]
