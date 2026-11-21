"""A hand-made flight for the report's tests: every number in it is chosen so
the expected statistics can be worked out by hand."""

from tests.flight_logs import entry, flight_log_lines, mark, state

# The hover's stretch: marks at 11.95 s and 15.95 s catch the state packets
# from 12.0 s to 15.9 s, 40 of them, 0.1 s apart.
HOVER_START_S, HOVER_END_S = 11.95, 15.95
# What the accelerometer reads on the ground, in milli-g.
BIAS_X, BIAS_Y = -4.0, 1.0


def state_line(tenth: int) -> dict:
    """The state packet at tenth / 10 s. Before 1 s the sensor is not ready
    (agz -999, wild agx). On the ground it reads the bias. In the hover agx is
    the bias plus a steady 2 milli-g, agy the bias plus or minus 3 alternating;
    pitch is 1 for the first 10 packets, roll -1 for the next 4, vgx 3 and vgy
    -5 for 2 packets each."""
    offset = tenth / 10
    if offset < 1:
        return state(offset, 0, agx=-500.0, agz=-999.0)
    values = {"agx": BIAS_X, "agy": BIAS_Y, "agz": -1000.0}
    if 12.0 - 1e-9 <= offset <= 15.9 + 1e-9:
        k = round((offset - 12.0) * 10)
        values |= {"agx": BIAS_X + 2.0, "agy": BIAS_Y + (3.0 if k % 2 == 0 else -3.0)}
        values |= {"pitch": 1 if k < 10 else 0, "roll": -1 if 10 <= k < 14 else 0}
        values |= {"vgx": 3 if k in (20, 21) else 0, "vgy": -5 if k in (30, 31) else 0}
    return state(offset, 0, **values)


def hand_made_lines(marks: list[float] | None = None) -> list[dict]:
    """flight_log_lines() with its one-a-second states swapped for 10 a second
    from state_line(), and Mark presses at the given offsets in seconds
    (the hover's two by default, numbered 1, 2, and so on)."""
    lines = [line for line in flight_log_lines() if line["type"] != "state"]
    lines += [state_line(tenth) for tenth in range(0, 201)]
    for number, offset in enumerate(
        [HOVER_START_S, HOVER_END_S] if marks is None else marks, start=1
    ):
        lines.append(mark(offset, number))
    lines.append(entry(0.0, "video-start", relayPort=11112))
    return sorted(lines, key=lambda line: line["t"])
