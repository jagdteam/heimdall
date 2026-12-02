"""Draws Heimdall's block diagram to block-diagram.png next to this script.

The README and the final report show this picture. Redraw it whenever the
system changes, from drone/ (its environment has matplotlib):

    uv run python ../docs/diagrams/draw_block_diagram.py
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402 (the backend must be set first)
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = Path(__file__).with_name("block-diagram.png")

# Arial where it exists (the report's font), else a font every machine has.
plt.rcParams["font.family"] = ["Arial", "Helvetica", "DejaVu Sans"]

INK = "#1A202C"
MUTED = "#4A5568"
NODE = ("#EBF4FF", "#2B6CB0")
SERVER = ("#F0FFF4", "#2F855A")
STORE = ("#FFFAF0", "#B7791F")
PERSON = ("#FAF5FF", "#6B46C1")
DRONE = ("#F7FAFC", "#718096")

fig, ax = plt.subplots(figsize=(16, 9.4))
ax.set_xlim(0, 16)
ax.set_ylim(0, 9.4)
ax.axis("off")


def box(x0, y0, x1, y1, colors, title=None, lines=(), dashed=False, title_size=11.5, pad=0.18):
    """A rounded box with a bold title and plain lines under it."""
    fill, edge = colors
    ax.add_patch(
        FancyBboxPatch(
            (x0, y0),
            x1 - x0,
            y1 - y0,
            boxstyle="round,pad=0,rounding_size=0.12",
            fc=fill,
            ec=edge,
            lw=1.6,
            ls=(0, (5, 3)) if dashed else "-",
        )
    )
    y = y1 - pad - 0.12
    if title:
        ax.text(x0 + pad, y, title, fontsize=title_size, fontweight="bold", color=INK, va="center")
        y -= 0.36
    for line in lines:
        ax.text(x0 + pad, y, line, fontsize=10, color=MUTED, va="center")
        y -= 0.29


def arrow(p0, p1, color=INK, dashed=False, both=False):
    """A straight arrow from p0 to p1."""
    ax.add_patch(
        FancyArrowPatch(
            p0,
            p1,
            arrowstyle="<|-|>" if both else "-|>",
            mutation_scale=16,
            color=color,
            lw=1.7,
            ls=(0, (5, 3)) if dashed else "-",
            shrinkA=0,
            shrinkB=0,
        )
    )


def label(x, y, text, color=INK, size=9.5, ha="center", rotation=0, weight="normal"):
    """Text on a white backing so it reads over lines."""
    ax.text(
        x,
        y,
        text,
        fontsize=size,
        color=color,
        ha=ha,
        va="center",
        rotation=rotation,
        fontweight=weight,
        bbox=dict(fc="white", ec="none", pad=1.5),
    )


# Node
box(0.3, 2.45, 5.5, 8.95, NODE, "Node: ESP32 DevKit V1", title_size=13)
box(
    0.55,
    7.0,
    5.25,
    8.3,
    ("white", NODE[1]),
    "Sensors",
    [
        "BMP280: air pressure, temperature",
        "MPU-6050: tilt, for tamper",
    ],
)
box(
    0.55,
    5.55,
    5.25,
    6.85,
    ("white", NODE[1]),
    "ATECC608A secure element",
    [
        "signs every reading (ES256 JWS)",
        "the private key never leaves the chip",
    ],
)
box(
    0.55,
    4.1,
    5.25,
    5.4,
    ("white", NODE[1]),
    "Firmware",
    [
        "reads every 5 s; buffers in flash when offline",
        "Wi-Fi rejoin with backoff; 15 s watchdog",
    ],
)
box(
    0.55,
    2.65,
    5.25,
    3.95,
    ("white", NODE[1]),
    "On the board",
    [
        "OLED + green LED: REF OK;  arm button",
        "orange LED + buzzer: tamper;  blue LED",
    ],
)

# Team machine
box(
    8.6,
    1.15,
    15.75,
    8.95,
    ("#FBFBFC", "#A0AEC0"),
    "Team machine: Gusion (Windows laptop)",
    title_size=13,
)
box(
    8.85,
    6.05,
    11.75,
    8.3,
    SERVER,
    "Mosquitto broker",
    [
        "Docker; TLS only, our own CA",
        "one login per device,",
        "each to its own topics",
        "holds every reading the",
        "server hasn't confirmed",
    ],
)
box(
    12.45,
    6.05,
    15.5,
    8.3,
    SERVER,
    "Python server",
    [
        "checks signature, body,",
        "(boot, seq) order and time",
        "node state: ok, stale, tamper",
        "drone altitude, ceiling alert",
        "signs an ack for each reading",
    ],
)
box(
    12.45,
    3.95,
    15.5,
    5.45,
    STORE,
    "InfluxDB",
    [
        "Docker; every signed message,",
        "rejects by reason, node state",
    ],
)
box(
    8.85,
    3.95,
    11.75,
    5.45,
    STORE,
    "Grafana",
    [
        "Docker; live reference, gaps,",
        "node state, drone altitude",
    ],
)
box(
    8.85,
    1.4,
    11.75,
    3.25,
    PERSON,
    "Operator",
    [
        "watches the dashboard",
        "and the ceiling alert",
        "clears a held tamper",
        "on the server",
    ],
)

# Node <-> broker over the radio
arrow((5.5, 7.75), (8.85, 7.75))
label(7.17, 8.05, "signed reading every 5 s", weight="bold")
label(7.17, 7.45, "Wi-Fi, MQTT over TLS :8883, QoS 1")
arrow((8.85, 6.6), (5.5, 6.6), color=SERVER[1])
label(7.17, 6.9, "signed ack", color=SERVER[1], weight="bold")
label(7.17, 6.38, "node shows REF OK only if ok", color=SERVER[1])

# Inside the team machine
arrow((11.75, 7.55), (12.45, 7.55))
arrow((12.45, 6.75), (11.75, 6.75), color=SERVER[1])
arrow((13.97, 6.05), (13.97, 5.45))
label(14.9, 5.75, "store, then confirm", size=9)
arrow((12.45, 4.7), (11.75, 4.7))
arrow((10.3, 3.95), (10.3, 3.25))

# Ungraded drone demo
box(0.3, 0.1, 7.6, 2.25, DRONE, "Ungraded drone demo", dashed=True, title_size=11.5)
box(0.55, 0.35, 2.75, 1.55, ("white", DRONE[1]), "Tello drone", ["no GPS indoors"])
box(
    3.75,
    0.35,
    7.35,
    1.55,
    ("white", DRONE[1]),
    "Gjallarhorn (laptop)",
    ["the only program that flies it"],
)
arrow((2.75, 0.95), (3.75, 0.95), color=DRONE[1], both=True)
ax.plot([7.35, 8.2], [0.95, 0.95], color=DRONE[1], lw=1.7, ls=(0, (5, 3)))
ax.plot([8.2, 8.2], [0.95, 6.15], color=DRONE[1], lw=1.7, ls=(0, (5, 3)))
arrow((8.2, 6.15), (8.85, 6.15), color=DRONE[1], dashed=True)
label(
    7.95,
    3.5,
    "signed drone state, MQTT over TLS (demo branch)",
    color=DRONE[1],
    size=9,
    rotation=90,
)

fig.savefig(OUT, dpi=170, bbox_inches="tight", facecolor="white")
print(f"wrote {OUT}")
