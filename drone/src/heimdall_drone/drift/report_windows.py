"""The hover windows of a flight report: cut by the pilot's Mark presses when
the log has them, else by the stretches flown with the sticks at zero."""

from dataclasses import dataclass

from heimdall_drone.drift.flight_log import STICKS_AT_ZERO, FlightLog, Stretch, line_seconds


@dataclass(frozen=True)
class HoverWindows:
    """The hovers to report: their stretches, how many marks the log holds,
    where the stretches came from ("marks" or "sticks at zero"), and a note
    (empty when there is nothing to flag)."""

    stretches: list[Stretch]
    mark_count: int
    source: str
    note: str


def _marks(log: FlightLog) -> list[float]:
    """The time of each Mark press, in the order written."""
    return [line_seconds(line) for line in log.lines if line["type"] == "mark"]


def hover_windows(log: FlightLog, min_hover_s: float) -> HoverWindows:
    """The hover windows of a flight, those shorter than min_hover_s dropped.
    Mark 1 starts a hover and mark 2 ends it, 3 and 4 the next, and so on. An
    odd number of marks cannot all be paired (the pilot missed one), so the
    windows then come from the zero-stick stretches, and the note says so."""
    marks = _marks(log)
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
    kept = [stretch for stretch in stretches if stretch.duration_s >= min_hover_s]
    return HoverWindows(kept, len(marks), source, note)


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
