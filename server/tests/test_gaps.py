"""Tests for the gap report's pure part, on made-up points: the gaps and the
evidence for each, the counts and uptime, and the text and CSV it is printed as.
test_gaps_influxdb.py reads the same findings back from a real InfluxDB."""

import csv

from heimdall_server.gap_output import format_report, write_csv
from heimdall_server.gaps import Event, NodeData, Sample, build_report

S = 1000
START = 1_800_000_000_000  # a time in 2027, in UTC milliseconds


def steady(first_s: int, last_s: int, boot: int = 1, seq: int = 1) -> list[Sample]:
    """Readings every 5 s from first_s to last_s seconds after START, inclusive,
    in the given boot with seq counting up from the given one."""
    return [
        Sample(START + at * S, boot, seq + index)
        for index, at in enumerate(range(first_s, last_s + 1, 5))
    ]


def beats(first_s: int, last_s: int) -> list[int]:
    """The times of the server's node_state points, every 5 s from first_s to last_s."""
    return [START + at * S for at in range(first_s, last_s + 1, 5)]


def report(data: NodeData, end_s: int = 120):
    """The report for a range from START to end_s seconds later."""
    return build_report("node-01", START, START + end_s * S, data)


def labels(gap) -> list[str]:
    """The labels of a gap, in the order the report gives them."""
    return [evidence.label for evidence in gap.evidence]


def test_clean_stretch_has_no_gaps_and_is_complete():
    """Readings every 5 s with none missing: all expected received, no gaps, uptime 100 %."""
    result = report(NodeData(steady(0, 115), beats(0, 115)))
    assert (result.expected, result.received) == (24, 24)
    assert result.percent == 100.0
    assert result.uptime_percent == 100.0
    assert result.gaps == []


def test_only_more_than_15_s_between_readings_is_a_gap():
    """Exactly 15 s between two readings is not a gap; a millisecond more is."""
    exact = [Sample(START, 1, 1), Sample(START + 15 * S, 1, 2), Sample(START + 30 * S, 1, 3)]
    over = [Sample(START, 1, 1), Sample(START + 15 * S + 1, 1, 2), Sample(START + 30 * S, 1, 3)]
    assert report(NodeData(exact), 30).gaps == []
    [gap] = report(NodeData(over), 30).gaps
    assert (gap.start_ms, gap.end_ms) == (START, START + 15 * S + 1)


def test_a_reboot_is_named_with_the_boot_before_and_after():
    """A higher boot after the gap is a reboot, shown as before -> after."""
    readings = steady(0, 20, boot=3, seq=10) + steady(60, 115, boot=4, seq=1)
    [gap] = report(NodeData(readings, beats(0, 115))).gaps
    assert labels(gap) == ["reboot", "node-offline"]
    assert gap.evidence[0].detail == "boot 3 -> 4"


def test_a_seq_jump_in_the_same_boot_counts_the_readings_missed():
    """Same boot on both sides and seq up by more than 1: that many readings were missed."""
    readings = steady(0, 20, seq=1) + steady(60, 115, seq=14)
    [gap] = report(NodeData(readings, beats(0, 115))).gaps
    assert labels(gap) == ["seq-jump", "node-offline"]
    assert gap.evidence[0].detail == "8 readings missed by seq"


def test_a_single_missed_reading_is_listed_as_a_seq_jump_though_under_15_s():
    """One reading missed in a boot: seq up by 2 and 10 s between neighbours, not
    over 15 s, is still listed, labelled seq-jump with how many were missed."""
    readings = steady(0, 20, seq=1) + steady(30, 115, seq=7)
    result = report(NodeData(readings, beats(0, 115)))
    [gap] = result.gaps
    assert (gap.start_ms, gap.end_ms) == (START + 20 * S, START + 30 * S)
    assert labels(gap) == ["seq-jump"]
    assert gap.evidence[0].detail == "1 readings missed by seq"
    assert (result.expected, result.received) == (24, 23)
    assert result.uptime_percent == 100.0


def test_a_quick_reboot_is_listed_as_a_reboot_though_under_15_s():
    """A higher boot between neighbours 10 s apart is listed, labelled reboot."""
    readings = steady(0, 20, boot=3, seq=10) + steady(30, 115, boot=4, seq=1)
    result = report(NodeData(readings, beats(0, 115)))
    [gap] = result.gaps
    assert (gap.start_ms, gap.end_ms) == (START + 20 * S, START + 30 * S)
    assert labels(gap) == ["reboot"]
    assert gap.evidence[0].detail == "boot 3 -> 4"
    assert (result.expected, result.received) == (24, 23)


def test_short_and_long_gaps_are_listed_in_time_order_and_nothing_is_counted_twice():
    """A short seq-jump, then a long gap holding its own seq-jump, then a short
    reboot: three entries, the long one once, and only it counts against uptime."""
    readings = (
        steady(0, 10, boot=1, seq=1)  # seq 1..3
        + steady(20, 30, boot=1, seq=5)  # one missed (seq 4), 10 s
        + steady(70, 80, boot=1, seq=15)  # 40 s gap, seq 7 -> 15, 7 missed
        + steady(90, 115, boot=2, seq=1)  # quick reboot, 10 s
    )
    result = report(NodeData(readings, beats(0, 115)))
    assert [(g.start_ms, g.end_ms) for g in result.gaps] == [
        (START + 10 * S, START + 20 * S),
        (START + 30 * S, START + 70 * S),
        (START + 80 * S, START + 90 * S),
    ]
    assert [labels(g)[0] for g in result.gaps] == ["seq-jump", "seq-jump", "reboot"]
    assert result.gaps[1].evidence[0].detail == "7 readings missed by seq"
    assert labels(result.gaps[1]) == ["seq-jump", "node-offline"]
    assert (result.expected, result.received) == (24, len(readings))
    assert round(result.uptime_percent, 2) == round((1 - 40 / 120) * 100, 2)


def test_a_gap_of_15_s_or_less_with_seq_up_by_one_and_the_same_boot_is_not_listed():
    """Slow readings with no seq jump and no boot change are not listed."""
    readings = steady(0, 20, seq=1) + steady(30, 115, seq=6)
    assert report(NodeData(readings, beats(0, 115))).gaps == []


def test_a_gap_with_no_evidence_is_unknown():
    """No sign of a reboot, a seq jump, rejects, or a reset, and no node_state
    point in the range to say whether the server was up: unknown, not a guess. A
    seq that went up by one is not a jump."""
    readings = steady(0, 20, seq=1) + steady(40, 115, seq=6)
    [gap] = report(NodeData(readings)).gaps
    assert labels(gap) == ["unknown"]


def test_no_node_state_for_over_15_s_means_the_server_was_down():
    """With no node_state point for more than 15 s inside the gap the server was
    not running; the same gap with state points all through it is the node being offline."""
    readings = steady(0, 20) + steady(80, 115, seq=40)
    down = report(NodeData(readings, beats(0, 25) + beats(75, 115))).gaps[0]
    assert labels(down) == ["seq-jump", "server-down"]
    assert down.evidence[1].detail == "no node_state for 50 s"
    up = report(NodeData(readings, beats(0, 115))).gaps[0]
    assert labels(up) == ["seq-jump", "node-offline"]


def test_a_server_down_for_part_of_a_gap_is_also_the_node_being_offline_while_it_was_up():
    """The server up for 60 s of a 100 s gap and down for the rest: both labels."""
    readings = steady(0, 10) + steady(110, 115, seq=30)
    states = beats(0, 70) + beats(105, 115)
    [gap] = report(NodeData(readings, states)).gaps
    assert labels(gap)[1:3] == ["server-down", "node-offline"]


def test_rejects_inside_a_gap_are_counted_by_reason_and_all_are_totalled():
    """Rejects inside the gap are named with counts per reason; the totals cover the whole range."""
    readings = steady(0, 20) + steady(60, 115, seq=9)
    rejects = [
        Event(START + 30 * S, "bad_signature"),
        Event(START + 31 * S, "bad_signature"),
        Event(START + 40 * S, "duplicate"),
        Event(START + 100 * S, "bad_signature"),
        Event(START + 130 * S, "replay"),  # after the range
    ]
    result = report(NodeData(readings, beats(0, 115), rejects))
    [rejected] = [e for e in result.gaps[0].evidence if e.label == "rejects"]
    assert rejected.detail == "bad_signature 2, duplicate 1"
    assert result.reject_totals == {"bad_signature": 3, "duplicate": 1}


def test_a_reset_inside_a_gap_is_named_with_its_reason():
    """A node_reset point inside the gap is a reset, with the operator's reason."""
    readings = steady(0, 20) + steady(60, 115, boot=1, seq=9)
    resets = [Event(START + 40 * S, "flash erased")]
    [gap] = report(NodeData(readings, beats(0, 115), resets=resets)).gaps
    assert [e.detail for e in gap.evidence if e.label == "reset"] == ["flash erased"]


def test_the_gaps_at_the_start_and_end_of_the_range_count():
    """The time from --start to the first reading and from the last reading to --end are gaps."""
    result = report(NodeData(steady(40, 80), beats(0, 120)))
    assert [(g.start_ms, g.end_ms) for g in result.gaps] == [
        (START, START + 40 * S),
        (START + 80 * S, START + 120 * S),
    ]
    assert labels(result.gaps[0]) == ["node-offline"]
    assert result.received == 9
    assert round(result.uptime_percent, 2) == 33.33


def test_no_readings_at_all_is_one_gap_over_the_whole_range():
    """A range with no readings is a single gap from --start to --end, and no uptime."""
    result = report(NodeData([], beats(0, 120)))
    [gap] = result.gaps
    assert (gap.start_ms, gap.end_ms) == (START, START + 120 * S)
    assert labels(gap) == ["node-offline"]
    assert result.uptime_percent == 0.0


def test_readings_outside_the_range_are_not_counted():
    """Only readings from --start up to but not including --end count."""
    result = report(NodeData(steady(-10, 120)), 60)
    assert result.received == 12


def test_the_text_names_each_gap_with_its_evidence():
    """The text gives the counts, uptime, each gap with its labels, and the reject totals."""
    readings = steady(0, 20, boot=3, seq=10) + steady(60, 115, boot=4, seq=1)
    rejects = [Event(START + 30 * S, "bad_signature")]
    text = format_report(report(NodeData(readings, beats(0, 115), rejects)))
    assert "readings: 17 of 24 expected (70.83 %)" in text
    assert "uptime: 66.67 %" in text
    assert "gap 1: 2027-01-15T08:00:20.000Z to 2027-01-15T08:01:00.000Z, 40 s" in text
    assert "  reboot: boot 3 -> 4" in text
    assert "  rejects: bad_signature 1" in text


def test_the_text_counts_gaps_over_15_s_and_names_the_short_ones_separately():
    """A short seq-jump is listed as a gap but not counted among the gaps over 15 s."""
    readings = steady(0, 20, seq=1) + steady(30, 115, seq=7)
    text = format_report(report(NodeData(readings, beats(0, 115))))
    assert "uptime: 100.00 % (0 gaps over 15 s, 0 s in all)" in text
    assert "also listed: 1 seq jumps or reboots with 15 s or less between readings" in text
    assert "gap 1: 2027-01-15T08:00:20.000Z to 2027-01-15T08:00:30.000Z, 10 s" in text
    assert "  seq-jump: 1 readings missed by seq" in text


def test_the_csv_has_one_row_per_gap(tmp_path):
    """--csv writes start, end, seconds, labels, and details for each gap."""
    readings = steady(0, 20, boot=3, seq=10) + steady(60, 115, boot=4, seq=1)
    path = tmp_path / "gaps.csv"
    write_csv(report(NodeData(readings, beats(0, 115))), path)
    with path.open(newline="") as saved:
        rows = list(csv.DictReader(saved))
    assert rows == [
        {
            "start": "2027-01-15T08:00:20.000Z",
            "end": "2027-01-15T08:01:00.000Z",
            "seconds": "40.000",
            "labels": "reboot node-offline",
            "details": "reboot: boot 3 -> 4; node-offline: server up for 40 s, no readings",
        }
    ]
