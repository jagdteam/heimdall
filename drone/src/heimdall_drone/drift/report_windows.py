"""The hover windows of a flight report: cut by the pilot's Mark presses when
the log has them, else by the stretches flown with the sticks at zero."""

from dataclasses import dataclass

from heimdall_drone.drift.flight_log import STICKS_AT_ZERO, FlightLog, Stretch, line_seconds

# The largest nudge value Hold sends; an rc value above it is the pilot's.
NUDGE_LIMIT = 20


@dataclass(frozen=True)
class HoverWindow(Stretch):
    """A hover: a Stretch that says whether Hold was on, and for a Hold-on
    one why it went off (empty when the log ends first)."""

    hold: bool = False
    why: str = ""


@dataclass(frozen=True)
class HoverWindows:
    """The hovers to report: their windows, how many marks the log holds,
    where the windows came from ("marks" or "sticks at zero"), and a note
    (empty when there is nothing to flag). hold_seen is whether the log has
    any hold event, which is when the report labels each window Hold on or off."""

    stretches: list[HoverWindow]
    mark_count: int
    source: str
    note: str
    hold_seen: bool = False


def _marks(log: FlightLog) -> list[float]:
    """The time of each Mark press, in the order written."""
    return [line_seconds(line) for line in log.lines if line["type"] == "mark"]


def _hold_windows(log: FlightLog) -> tuple[list[HoverWindow], bool, str]:
    """The Hold-on windows (each hold on to the next hold off), whether the log
    has any hold event, and a note when an on has no off (it ends at the log's
    last line)."""
    events = [line for line in log.lines if line["type"] == "hold"]
    windows: list[HoverWindow] = []
    start, note = None, ""
    for line in events:
        if line.get("on") and start is None:
            start = line_seconds(line)
        elif not line.get("on") and start is not None:
            windows.append(HoverWindow(start, line_seconds(line), True, str(line.get("why", ""))))
            start = None
    if start is not None:
        windows.append(HoverWindow(start, line_seconds(log.lines[-1]), True, ""))
        note = "a Hold on has no Hold off after it; that window ends at the log's last line"
    return windows, bool(events), note


def _overlaps(window: Stretch, others: list[HoverWindow]) -> bool:
    """Whether window shares any time with one of others."""
    return any(window.start_s < o.end_s and o.start_s < window.end_s for o in others)


def hover_windows(log: FlightLog, min_hover_s: float) -> HoverWindows:
    """The hover windows of a flight, those shorter than min_hover_s dropped.
    Mark 1 starts a hover and mark 2 ends it, 3 and 4 the next, and so on. An
    odd number of marks cannot all be paired (the pilot missed one), so the
    windows then come from the zero-stick stretches, and the note says so."""
    marks = _marks(log)
    holds, hold_seen, hold_note = _hold_windows(log)
    note = ""
    if marks and len(marks) % 2 == 0:
        stretches = [Stretch(marks[i], marks[i + 1]) for i in range(0, len(marks), 2)]
        source = "marks"
    else:
        stretches, source = log.hovers(), "sticks at zero"
        if marks:
            note = (
                f"{len(marks)} marks is an odd number, so they cannot be paired; "
                "hovers are taken from the sticks at zero instead"
            )
    off = [
        HoverWindow(s.start_s, s.end_s)
        for s in stretches
        if s.duration_s >= min_hover_s and not _overlaps(s, holds)
    ]
    on = [w for w in holds if w.duration_s >= min_hover_s]
    kept = sorted(off + on, key=lambda w: w.start_s)
    note = "; ".join(x for x in (note, hold_note) if x)
    return HoverWindows(kept, len(marks), source, note, hold_seen)


def rc_nonzero_inside(log: FlightLog, window: Stretch) -> bool:
    """Whether any stick was off center inside the window: an rc line other
    than all zeros inside it (the one ending it does not count), or the one in
    force when it starts."""
    in_force_nonzero = False
    for line in log.lines:
        if line["type"] != "rc":
            continue
        when, nonzero = line_seconds(line), line["last"] != STICKS_AT_ZERO
        if when <= window.start_s:
            in_force_nonzero = nonzero
        elif when < window.end_s and nonzero:
            return True
    return in_force_nonzero


@dataclass(frozen=True)
class Nudges:
    """What Hold's nudges did inside a Hold-on window: the biggest left/right
    and forward/back values, the share of rc frames that were nonzero, how many
    times the left/right nudge changed sign (a rocking hint), the hold-off
    reason, and whether any rc value went over NUDGE_LIMIT (the pilot's)."""

    max_lr: int
    max_fb: int
    nonzero_share: float
    lr_flips: int
    why: str
    pilot_input: bool


def _rc_values(line: dict) -> list[int]:
    """The numbers of an rc line's text ("rc a b c d"); empty when unreadable."""
    try:
        return [int(x) for x in str(line["last"]).split()[1:]]
    except (KeyError, ValueError):
        return []


def nudges_inside(log: FlightLog, window: HoverWindow) -> Nudges:
    """Summarises the rc lines from window's start up to (not including) its end."""
    rcs = [
        line
        for line in log.lines
        if line["type"] == "rc" and window.start_s <= line_seconds(line) < window.end_s
    ]
    values = [_rc_values(line) for line in rcs]
    pairs = [v for v in values if len(v) >= 2]
    max_lr = max((abs(v[0]) for v in pairs), default=0)
    max_fb = max((abs(v[1]) for v in pairs), default=0)
    pilot = any(abs(x) > NUDGE_LIMIT for v in values for x in v)
    frames = [(line.get("count", 1), any(v)) for line, v in zip(rcs, values, strict=True)]
    total = sum(count for count, _ in frames)
    nonzero = sum(count for count, moved in frames if moved)
    signs = [1 if v[0] > 0 else -1 for v in pairs if v[0] != 0]
    flips = sum(1 for a, b in zip(signs, signs[1:], strict=False) if a != b)
    return Nudges(max_lr, max_fb, nonzero / total if total else 0.0, flips, window.why, pilot)
