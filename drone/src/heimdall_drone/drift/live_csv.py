"""The live tracker's recorded CSV (columns seq, ts, sent, dx, dy, ok, and ds in
newer files), summed
over a hover to check it against the offline slide."""

import csv
import math
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LiveRow:
    """One message the live tracker sent: when (seconds since 1970), the slide
    it reported, whether it could follow the picture (dx, dy are 0 if not), and
    the picture's scale since the previous frame (1.0 when not recorded)."""

    ts_s: float
    dx: float
    dy: float
    ok: bool
    ds: float = 1.0


@dataclass(frozen=True)
class LiveSum:
    """The live tracker's slide summed over a stretch, from this many rows."""

    dx: float
    dy: float
    rows: int


def read_live(path: Path) -> list[LiveRow]:
    """Reads the live CSV, with or without the ds column. ts is UTC milliseconds; ok is
    true/false or 1/0.
    Raises OSError when it cannot be read, ValueError (naming the file and
    row) when a row's numbers are not numbers."""
    rows = []
    with Path(path).open(newline="", encoding="utf-8") as file:
        for number, row in enumerate(csv.DictReader(file), start=2):
            ok = row["ok"].strip().lower() in ("true", "1")
            try:
                dx, dy = (float(row[key]) if ok else 0.0 for key in ("dx", "dy"))
                ds = float(row["ds"]) if (row.get("ds") or "").strip() else 1.0
                rows.append(LiveRow(float(row["ts"]) / 1000, dx, dy, ok, ds))
            except ValueError as error:
                raise ValueError(f"{path} line {number}: bad number: {error}") from error
    return rows


def live_sum(rows: list[LiveRow], start_s: float, end_s: float) -> LiveSum:
    """The slide summed over the rows that are ok with a time from start_s to end_s."""
    inside = [row for row in rows if row.ok and start_s <= row.ts_s <= end_s]
    return LiveSum(sum(r.dx for r in inside), sum(r.dy for r in inside), len(inside))


def percent_difference(live: float, offline: float) -> float:
    """How far live is from offline, as a percent of offline; NaN when offline is 0."""
    return (live - offline) / abs(offline) * 100 if offline else math.nan
