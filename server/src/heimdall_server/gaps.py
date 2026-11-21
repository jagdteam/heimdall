"""The gap report for the reliability run: of the readings a node should have
sent in a time range, how many came, how much of the range the node was not
silent, and every gap between readings with the evidence found for its cause, and every
seq jump or boot change between neighbours, however short the time between them.

The gap finding is pure: it works on the points already read, so it is tested
without InfluxDB (gap_reader.py reads the points, gap_output.py prints the
report). Times are UTC milliseconds, as the readings carry them.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import pairwise

# The node sends one reading every 5 s (docs/data-schema.md), so a range holds
# one expected reading for each 5 s of it.
READING_INTERVAL_MS = 5_000

# Between two readings, more than this is a gap. A shorter stretch is listed
# only for a reboot or seq-jump between the two. It is also the longest the
# server may go without a node_state point (written every 5 s) while it runs.
GAP_MS = 15_000


@dataclass(frozen=True)
class Sample:
    """One stored reading, as far as gaps care: when it was taken, and its boot and seq."""

    at_ms: int
    boot: int
    seq: int


@dataclass(frozen=True)
class Event:
    """A node_reject (text is its reason, count how many it stands for) or a
    node_reset (text is the operator's reason), and when it was written."""

    at_ms: int
    text: str
    count: int = 1


@dataclass(frozen=True)
class NodeData:
    """The points of one node over a range, each list oldest first: its
    readings, the times of its node_state points, its rejects, and its resets."""

    readings: list[Sample]
    states: list[int] = field(default_factory=list)
    rejects: list[Event] = field(default_factory=list)
    resets: list[Event] = field(default_factory=list)


@dataclass(frozen=True)
class Evidence:
    """One finding about a gap: a short label and what was found."""

    label: str
    detail: str


@dataclass(frozen=True)
class Gap:
    """A stretch with no reading, from one reading (or the start of the range)
    to the next (or the end), and what was found in it. It is listed if it is
    longer than 15 s, or if the readings on its two sides show a reboot or a
    seq-jump; only the longer ones count against uptime."""

    start_ms: int
    end_ms: int
    evidence: list[Evidence]

    @property
    def long(self) -> bool:
        """Whether the gap is longer than 15 s."""
        return self.end_ms - self.start_ms > GAP_MS

    @property
    def seconds(self) -> float:
        """How long the gap is, in seconds."""
        return (self.end_ms - self.start_ms) / 1000


@dataclass(frozen=True)
class Report:
    """What the run is graded on for one node over a range: readings expected
    against received, the gaps, and every reject by reason."""

    node: str
    start_ms: int
    end_ms: int
    expected: int
    received: int
    gaps: list[Gap]
    reject_totals: dict[str, int]

    @property
    def percent(self) -> float | None:
        """Received as a percentage of expected, or None for a range too short to expect any."""
        return self.received / self.expected * 100 if self.expected else None

    @property
    def uptime_percent(self) -> float:
        """The share of the range not inside a gap, as a percentage."""
        silent = sum(gap.end_ms - gap.start_ms for gap in self.gaps if gap.long)
        return (1 - silent / (self.end_ms - self.start_ms)) * 100


def length_text(milliseconds: int) -> str:
    """A length as whole hours, minutes, and seconds, such as "1 h 2 min 3 s"."""
    hours, rest = divmod(round(milliseconds / 1000), 3600)
    minutes, seconds = divmod(rest, 60)
    parts = [f"{hours} h"] if hours else []
    parts += [f"{minutes} min"] if minutes else []
    parts += [f"{seconds} s"] if seconds or not parts else []
    return " ".join(parts)


def counts(events: list[Event]) -> dict[str, int]:
    """How many each text has among the events, by text."""
    totals: dict[str, int] = {}
    for event in events:
        totals[event.text] = totals.get(event.text, 0) + event.count
    return dict(sorted(totals.items()))


def counts_text(totals: dict[str, int]) -> str:
    """The counts as text, such as "bad_signature 2, replay 1"."""
    return ", ".join(f"{text} {count}" for text, count in totals.items())


def within(events: list[Event], begin: int, finish: int) -> list[Event]:
    """The events from begin to finish, both included."""
    return [event for event in events if begin <= event.at_ms <= finish]


def server_evidence(states: list[int], begin: int, finish: int) -> list[Evidence]:
    """What the node_state points say about the server in a gap. The server
    writes one every 5 s while it runs, so a stretch of more than 15 s without
    one, counting the gap's ends as points, is the server not running: server-down.
    More than 15 s of the gap with the server up and no readings is node-offline."""
    inside = states[bisect_left(states, begin) : bisect_right(states, finish)]
    holes = [after - before for before, after in pairwise([begin, *inside, finish])]
    down = [hole for hole in holes if hole > GAP_MS]
    up = finish - begin - sum(down)
    found = []
    if down:
        found.append(Evidence("server-down", f"no node_state for {length_text(max(down))}"))
    if up > GAP_MS:
        found.append(Evidence("node-offline", f"server up for {length_text(up)}, no readings"))
    return found


def reading_evidence(before: Sample | None, after: Sample | None) -> list[Evidence]:
    """What the readings on both sides of a gap say: a higher boot after it is
    a reboot, and the same boot with seq up by more than 1 is a seq-jump."""
    if before is None or after is None:
        return []
    if after.boot > before.boot:
        return [Evidence("reboot", f"boot {before.boot} -> {after.boot}")]
    if after.boot == before.boot and after.seq - before.seq > 1:
        missed = after.seq - before.seq - 1
        noun = "reading" if missed == 1 else "readings"
        return [Evidence("seq-jump", f"{missed} {noun} missed by seq")]
    return []


def gap_evidence(data: NodeData, begin: int, finish: int, ends: tuple) -> list[Evidence]:
    """Every finding for the gap from begin to finish with the readings
    (before, after) at its ends: reboot or seq-jump, then server-down,
    node-offline, rejects, and reset; unknown when there is none. Without a
    single node_state point in the range the server's state cannot be judged."""
    found = reading_evidence(*ends)
    if data.states:
        found += server_evidence(data.states, begin, finish)
    rejects = within(data.rejects, begin, finish)
    if rejects:
        found.append(Evidence("rejects", counts_text(counts(rejects))))
    found += [Evidence("reset", reset.text) for reset in within(data.resets, begin, finish)]
    return found or [Evidence("unknown", "no evidence found in or at the edges of the gap")]


def gap_ends(readings: list[Sample], start_ms: int, end_ms: int) -> Iterator[tuple]:
    """Each stretch between neighbours of the readings, the range's ends
    included, as (begin, finish, reading before or None, reading after or None)."""
    neighbours = [None, *readings, None]
    for before, after in pairwise(neighbours):
        begin = start_ms if before is None else before.at_ms
        finish = end_ms if after is None else after.at_ms
        yield begin, finish, before, after


def find_gaps(data: NodeData, start_ms: int, end_ms: int) -> list[Gap]:
    """Every stretch of more than 15 s with no reading in the range, and every
    shorter one between neighbours with a reboot or seq-jump, with its evidence,
    oldest first. data holds only points in the range; start_ms and end_ms are its ends."""
    ordered = sorted(data.readings, key=lambda sample: (sample.at_ms, sample.boot, sample.seq))
    return [
        Gap(begin, finish, gap_evidence(data, begin, finish, (before, after)))
        for begin, finish, before, after in gap_ends(ordered, start_ms, end_ms)
        if finish - begin > GAP_MS or reading_evidence(before, after)
    ]


def build_report(node: str, start_ms: int, end_ms: int, data: NodeData) -> Report:
    """The report for the node over the range from start_ms up to but not
    including end_ms: one reading expected for each 5 s of it. Points outside
    the range are left out."""
    in_range = NodeData(
        readings=[r for r in data.readings if start_ms <= r.at_ms < end_ms],
        states=sorted(at for at in data.states if start_ms <= at <= end_ms),
        rejects=[e for e in data.rejects if start_ms <= e.at_ms < end_ms],
        resets=[e for e in data.resets if start_ms <= e.at_ms < end_ms],
    )
    return Report(
        node=node,
        start_ms=start_ms,
        end_ms=end_ms,
        expected=(end_ms - start_ms) // READING_INTERVAL_MS,
        received=len(in_range.readings),
        gaps=find_gaps(in_range, start_ms, end_ms),
        reject_totals=counts(in_range.rejects),
    )
