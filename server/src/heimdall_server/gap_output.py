"""The gap report as the operator reads it: short plain text for the terminal,
and a CSV file with one row per gap."""

import csv
from pathlib import Path

from heimdall_server.gaps import Report, counts_text, length_text
from heimdall_server.store import EPOCH, ONE_MS


def iso(at_ms: int) -> str:
    """A time in UTC milliseconds as ISO 8601 to the millisecond, ending in Z."""
    when = EPOCH + at_ms * ONE_MS
    return when.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def format_report(report: Report) -> str:
    """The report as short plain text for the terminal."""
    percent = "n/a" if report.percent is None else f"{report.percent:.2f} %"
    long_gaps = [gap for gap in report.gaps if gap.long]
    silent = sum(gap.end_ms - gap.start_ms for gap in long_gaps)
    short = len(report.gaps) - len(long_gaps)
    lines = [
        f"{report.node}: {iso(report.start_ms)} to {iso(report.end_ms)} "
        f"({length_text(report.end_ms - report.start_ms)})",
        f"readings: {report.received} of {report.expected} expected ({percent})",
        f"uptime: {report.uptime_percent:.2f} % "
        f"({len(long_gaps)} gaps over 15 s, {length_text(silent)} in all)",
    ]
    if short:
        lines.append(
            f"also listed: {short} seq jumps or reboots with 15 s or less between readings"
        )
    for number, gap in enumerate(report.gaps, start=1):
        length = length_text(gap.end_ms - gap.start_ms)
        lines.append(f"gap {number}: {iso(gap.start_ms)} to {iso(gap.end_ms)}, {length}")
        lines += [f"  {item.label}: {item.detail}" for item in gap.evidence]
    lines.append(f"rejects over the range: {counts_text(report.reject_totals) or 'none'}")
    return "\n".join(lines)


def write_csv(report: Report, path: Path) -> None:
    """Writes one row per gap to the CSV file: start, end, seconds, labels
    (space apart), and details (label: what was found, semicolon apart)."""
    with path.open("w", newline="") as saved:
        writer = csv.writer(saved)
        writer.writerow(["start", "end", "seconds", "labels", "details"])
        for gap in report.gaps:
            labels = " ".join(item.label for item in gap.evidence)
            details = "; ".join(f"{item.label}: {item.detail}" for item in gap.evidence)
            writer.writerow(
                [iso(gap.start_ms), iso(gap.end_ms), f"{gap.seconds:.3f}", labels, details]
            )
