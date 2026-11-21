"""Made-up Gjallarhorn flight logs for the tests, shaped like the real ones:
one JSON object per line, each with its ISO time "t" and its "type"."""

import json
from datetime import UTC, datetime
from pathlib import Path

# When the made-up video's first frame arrived, in seconds since 1970.
EPOCH = 1794869511.0


def entry(offset_s: float, kind: str, **fields: object) -> dict:
    """One log line offset_s seconds after EPOCH."""
    when = datetime.fromtimestamp(EPOCH + offset_s, UTC)
    return {
        "t": when.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "type": kind,
        **fields,
    }


def state(offset_s: float, yaw: int, **fields: object) -> dict:
    """A state packet line with the drone facing yaw degrees, level and still;
    fields (pitch, agx, tof, and so on) replace any of the other values."""
    values = {"pitch": 0, "roll": 0, "tof": 120, "h": 100, "vgx": 0, "vgy": 0, "vgz": 0}
    values |= {"agx": 0.0, "agy": 0.0, "agz": -1000.0} | fields
    return entry(offset_s, "state", yaw=yaw, **values)


def mark(offset_s: float, number: int) -> dict:
    """A Mark button press line, the number-th of the flight."""
    return entry(offset_s, "mark", n=number)


def flight_log_lines(yaws: list[int] | None = None) -> list[dict]:
    """A flight: video from 0 s, takeoff at 8 s, flying from 10 s, sticks at
    zero from 11 s, a forward move at 17 s, zero again from 18 s, landing at
    20 s. One state line a second, facing yaws[i] at i seconds (0 by default)."""
    yaws = yaws if yaws is not None else [0] * 25
    lines = [entry(-20, "session", mode="real")]
    lines.append(entry(0.08, "video-first-frame", epochMs=EPOCH * 1000, width=960, height=720))
    lines += [state(second, yaw) for second, yaw in enumerate(yaws)]
    lines += [entry(8, "phase", phase="takingoff", basePhase="takingoff")]
    lines += [entry(10, "phase", phase="flying", basePhase="flying")]
    lines += [entry(11 + i * 0.05, "rc", count=1, last="rc 0 0 0 0") for i in range(3)]
    lines += [entry(17, "rc", count=1, last="rc 0 20 0 0")]
    lines += [entry(18, "rc", count=1, last="rc 0 0 0 0")]
    lines += [entry(20, "phase", phase="landing", basePhase="landing")]
    lines += [entry(22, "phase", phase="sdk", basePhase="sdk")]
    return sorted(lines, key=lambda line: line["t"])


def write_flight_log(path: Path, lines: list[dict]) -> Path:
    """Writes lines to path, one JSON object per line as Gjallarhorn does, and returns path."""
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    return path
