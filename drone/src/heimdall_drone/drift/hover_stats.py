"""What the Tello's state packets say about a hover: tilt, speed and
acceleration, each with what they can and cannot tell."""

from dataclasses import dataclass

import numpy as np

from heimdall_drone.drift.flight_log import Stretch, line_seconds

# One milli-g in metres per second squared.
MILLI_G_MS2 = 9.81e-3
# agz reads this until the sensor is ready after boot; such packets are skipped.
AGZ_NOT_READY = -999
# With no packet before takeoff, the bias is taken from this many packets
# at most, from the ones lying on the ground (tof this many cm or less).
BIAS_FALLBACK_PACKETS = 50
ON_GROUND_TOF_CM = 10


@dataclass(frozen=True)
class StatePackets:
    """The state packets of a flight as arrays, one entry per packet, in time order."""

    t_s: np.ndarray
    pitch: np.ndarray
    roll: np.ndarray
    yaw: np.ndarray
    vgx: np.ndarray
    vgy: np.ndarray
    agx: np.ndarray
    agy: np.ndarray
    agz: np.ndarray
    tof: np.ndarray
    h: np.ndarray

    FIELDS = ("pitch", "roll", "yaw", "vgx", "vgy", "agx", "agy", "agz", "tof", "h")

    @classmethod
    def from_lines(cls, lines: list[dict]) -> "StatePackets":
        """Collects the state lines of a flight log."""
        states = [line for line in lines if line["type"] == "state"]
        columns = {name: np.array([line[name] for line in states]) for name in cls.FIELDS}
        return cls(np.array([line_seconds(line) for line in states]), **columns)

    def __len__(self) -> int:
        """How many packets."""
        return len(self.t_s)

    def where(self, mask: np.ndarray) -> "StatePackets":
        """The packets the boolean mask picks."""
        picked = {name: getattr(self, name)[mask] for name in self.FIELDS}
        return StatePackets(self.t_s[mask], **picked)

    def between(self, start_s: float, end_s: float) -> "StatePackets":
        """The packets from start_s to end_s, both included."""
        return self.where((self.t_s >= start_s) & (self.t_s <= end_s))


@dataclass(frozen=True)
class GroundBias:
    """What the accelerometer reads sitting still on the ground, agx and agy in
    milli-g, and where that was taken from."""

    x: float
    y: float
    source: str


def ground_bias(packets: StatePackets, before_takeoff: Stretch | None) -> GroundBias:
    """The mean agx and agy over the stretch before takeoff, skipping packets
    whose agz is not ready. With no usable packet there, the first 50 packets
    on the ground (tof 10 cm or less) are used; with none of those, the bias
    is 0, 0 and the source says so."""
    ready = packets.agz != AGZ_NOT_READY
    if before_takeoff is not None:
        before = packets.where(
            ready & (packets.t_s >= before_takeoff.start_s) & (packets.t_s <= before_takeoff.end_s)
        )
        if len(before):
            return GroundBias(float(before.agx.mean()), float(before.agy.mean()), "before takeoff")
    grounded = packets.where(ready & (packets.tof <= ON_GROUND_TOF_CM))
    if len(grounded):
        first = grounded.where(np.arange(len(grounded)) < BIAS_FALLBACK_PACKETS)
        return GroundBias(
            float(first.agx.mean()), float(first.agy.mean()), "first packets on the ground"
        )
    return GroundBias(0.0, 0.0, "none found, so 0")


@dataclass(frozen=True)
class TiltStats:
    """The distinct whole-degree pitch and roll readings of a hover (sorted),
    and the share of packets with either one off zero."""

    pitches: list[int]
    rolls: list[int]
    nonzero_share: float


def tilt_stats(hover: StatePackets) -> TiltStats:
    """Tilt over a hover's packets."""
    off_level = (hover.pitch != 0) | (hover.roll != 0)
    return TiltStats(
        sorted(int(v) for v in np.unique(hover.pitch)),
        sorted(int(v) for v in np.unique(hover.roll)),
        float(off_level.mean()) if len(hover) else 0.0,
    )


@dataclass(frozen=True)
class SpeedStats:
    """The share of packets with vgx or vgy off zero, and the largest reading."""

    nonzero_share: float
    max_abs: int


def speed_stats(hover: StatePackets) -> SpeedStats:
    """Speed over a hover's packets."""
    moving = (hover.vgx != 0) | (hover.vgy != 0)
    largest = max(np.abs(hover.vgx).max(initial=0), np.abs(hover.vgy).max(initial=0))
    return SpeedStats(float(moving.mean()) if len(hover) else 0.0, int(largest))


@dataclass(frozen=True)
class AccelStats:
    """agx and agy over a hover after the ground bias: mean and standard
    deviation in milli-g, and the double integral in metres. The integral is
    bias and noise, not position: a fixed 1 milli-g error alone adds 0.5 cm in 1 s
    and 12 cm in 5 s."""

    mean_x: float
    mean_y: float
    std_x: float
    std_y: float
    position_x_m: float
    position_y_m: float


def _integrate_twice(t_s: np.ndarray, accel_ms2: np.ndarray) -> float:
    """Distance in metres from integrating acceleration twice (trapezoids),
    starting at rest at the first packet."""
    steps = np.diff(t_s)
    speed = np.concatenate([[0.0], np.cumsum((accel_ms2[1:] + accel_ms2[:-1]) / 2 * steps)])
    return float(np.sum((speed[1:] + speed[:-1]) / 2 * steps))


def accel_stats(hover: StatePackets, bias: GroundBias) -> AccelStats:
    """Acceleration over a hover's packets, the ground bias taken off."""
    ax, ay = hover.agx - bias.x, hover.agy - bias.y
    if len(hover) < 2:
        return AccelStats(float(ax.mean()), float(ay.mean()), 0.0, 0.0, 0.0, 0.0)
    return AccelStats(
        float(ax.mean()),
        float(ay.mean()),
        float(ax.std()),
        float(ay.std()),
        _integrate_twice(hover.t_s, ax * MILLI_G_MS2),
        _integrate_twice(hover.t_s, ay * MILLI_G_MS2),
    )
