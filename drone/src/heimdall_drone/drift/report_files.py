"""The files a flight report writes for each hover: a CSV of every state
packet with the camera's build-up beside it, and a chart of the same."""

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from heimdall_drone.drift.flight_log import Stretch
from heimdall_drone.drift.hover_camera import cumulative
from heimdall_drone.drift.hover_stats import StatePackets
from heimdall_drone.drift.shift_series import ShiftSeries

# Colorblind-safe pair (Okabe and Ito): blue and vermilion.
BLUE, VERMILION = "#0072B2", "#D55E00"
CSV_COLUMNS = [
    "time_s", "pitch", "roll", "vgx", "vgy", "agx", "agy", "tof", "yaw",
    "camera_dx_px", "camera_dy_px", "camera_scale",
]  # fmt: skip


@dataclass(frozen=True)
class HoverTable:
    """One hover, one entry per state packet: its state readings (packets) and
    the camera's slide and scale since the hover began at that packet's time;
    time_s counts from the hover's start; marks_s are the Mark presses inside it."""

    time_s: np.ndarray
    packets: StatePackets
    camera_dx: np.ndarray
    camera_dy: np.ndarray
    camera_scale: np.ndarray
    marks_s: list[float]
    hold: bool = False  # Whether Hold was on for the whole hover.


def build_table(
    packets: StatePackets,
    series: ShiftSeries,
    window: Stretch,
    marks_s: list[float],
    hold: bool = False,
) -> HoverTable:
    """The table of the state packets inside window, the camera's build-up
    read at each packet's time, the marks (absolute seconds) inside it, and
    whether Hold was on."""
    hover = packets.between(window.start_s, window.end_s)
    dx, dy, scale = cumulative(series, window.start_s, window.end_s, hover.t_s)
    inside = [m - window.start_s for m in marks_s if window.start_s <= m <= window.end_s]
    return HoverTable(hover.t_s - window.start_s, hover, dx, dy, scale, inside, hold)


def write_csv(path: Path, table: HoverTable, with_hold: bool = False) -> None:
    """Writes one row per state packet of the hover; with_hold adds a last
    column, hold, 1 when Hold was on and 0 when not (only for a log with hold
    events, so a log without them keeps its old columns)."""
    p = table.packets
    columns = [
        table.time_s, p.pitch, p.roll, p.vgx, p.vgy, p.agx, p.agy, p.tof, p.yaw,
        table.camera_dx, table.camera_dy, table.camera_scale,
    ]  # fmt: skip
    if with_hold:
        columns.append([int(table.hold)] * len(table.time_s))
    with Path(path).open("w", newline="", encoding="utf-8") as file:
        out = csv.writer(file)
        out.writerow([*CSV_COLUMNS, "hold"] if with_hold else CSV_COLUMNS)
        for row in zip(*columns, strict=True):
            out.writerow([f"{value:.3f}" if isinstance(value, float) else value for value in row])


def write_png(path: Path, table: HoverTable, title: str) -> None:
    """Draws the hover as four panels sharing one time axis (camera slide,
    tilt, speed, acceleration), the Mark presses as vertical lines. Raises
    ImportError when matplotlib is not installed."""
    import matplotlib  # An optional extra: imported only when a chart is drawn.

    matplotlib.use("Agg")  # Draw to a file, never to a window.
    import matplotlib.pyplot as plt

    p = table.packets
    panels = [
        ("camera slide (px)", [("dx", table.camera_dx), ("dy", table.camera_dy)]),
        ("tilt (deg, whole degrees only)", [("pitch", p.pitch), ("roll", p.roll)]),
        ("speed (vgx, vgy)", [("vgx", p.vgx), ("vgy", p.vgy)]),
        ("acceleration (milli-g)", [("agx", p.agx), ("agy", p.agy)]),
    ]
    figure, axes = plt.subplots(4, 1, sharex=True, figsize=(9, 9), constrained_layout=True)
    for axis, (label, lines) in zip(axes, panels, strict=True):
        for (name, values), color in zip(lines, (BLUE, VERMILION), strict=True):
            axis.plot(table.time_s, values, label=name, color=color, linewidth=1.5)
        for mark in table.marks_s:
            axis.axvline(mark, color="gray", linestyle="--", linewidth=1)
        if table.hold:
            axis.set_facecolor("#E8F1F8")  # Hold on: the whole hover is shaded.
        axis.set_ylabel(label)
        axis.legend(loc="upper right")
        axis.grid(alpha=0.3)
    axes[-1].set_xlabel("time since the hover began (s)")
    figure.suptitle(title)
    figure.savefig(path, dpi=110)
    plt.close(figure)
