"""Tests for the gap report read back from a real InfluxDB from infra/, logged
in with the server's own token: a clean stretch, a reboot, a server outage, a node
offline with the server up, rejects, a reset, and the edge gaps, then the command
run as server/README.md says (python -m heimdall_server gap-report). They need
Docker; conftest.py starts and removes InfluxDB."""

import csv
from datetime import UTC, datetime

import pytest
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

from heimdall_server.gap_reader import read_report
from heimdall_server.gaps import Sample
from heimdall_server.settings import InfluxSettings
from tests.influxdb_setup import now_ms, reading
from tests.test_gaps import START, S, beats, labels, steady
from tests.test_reset_node import run_command


def influx_report(influxdb, node: str, end_s: int, start_ms: int):
    """The report for the node from start_ms to end_s seconds later, read from the test InfluxDB."""
    settings = InfluxSettings.from_env(influxdb.env())
    return read_report(settings, node, start_ms, start_ms + end_s * S)


def start_now() -> int:
    """A start on a whole 5 s, an hour ago, so every point written is in the past."""
    return (now_ms() - 3_600_000) // 5000 * 5000


def write_points(influxdb, points: list[Point]) -> None:
    """Writes the points straight to InfluxDB with the server's token, at the times they carry."""
    with InfluxDBClient(url=influxdb.url, token=influxdb.token, org=influxdb.org) as client:
        client.write_api(write_options=SYNCHRONOUS).write(bucket=influxdb.bucket, record=points)


def states_at(node: str, times_ms: list[int]) -> list[Point]:
    """node_state points for the node at the given times."""
    return [
        Point("node_state").tag("node", node).field("state", "ok").time(at, WritePrecision.MS)
        for at in times_ms
    ]


def store_readings(store, node: str, samples: list[Sample]) -> None:
    """Writes the samples as the node's readings through the server's store."""
    for sample in samples:
        store.write_reading(reading(node, sample.boot, sample.seq, ts=sample.at_ms))


def shifted(samples: list[Sample], start_ms: int) -> list[Sample]:
    """The samples moved from the tests' START to start_ms."""
    return [Sample(s.at_ms - START + start_ms, s.boot, s.seq) for s in samples]


def test_a_clean_stretch_read_from_influxdb(store, influxdb, node_id):
    """Readings every 5 s with the server up all through: no gaps, 100 %."""
    start = start_now()
    store_readings(store, node_id, shifted(steady(0, 115), start))
    write_points(influxdb, states_at(node_id, [start + at - START for at in beats(0, 115)]))
    result = influx_report(influxdb, node_id, 120, start)
    assert (result.expected, result.received, result.percent) == (24, 24, 100.0)
    assert result.gaps == []
    assert result.uptime_percent == 100.0


def test_a_node_reboot_read_from_influxdb(store, influxdb, node_id):
    """A boot that went up across the gap is a reboot."""
    start = start_now()
    samples = steady(0, 20, boot=3, seq=10) + steady(60, 115, boot=4, seq=1)
    store_readings(store, node_id, shifted(samples, start))
    write_points(influxdb, states_at(node_id, [start + at - START for at in beats(0, 115)]))
    [gap] = influx_report(influxdb, node_id, 120, start).gaps
    assert labels(gap)[0] == "reboot"
    assert gap.evidence[0].detail == "boot 3 -> 4"


def test_a_single_missed_reading_read_from_influxdb(store, influxdb, node_id):
    """One reading missed by seq, 10 s between neighbours, is listed as a seq-jump."""
    start = start_now()
    samples = steady(0, 20, seq=1) + steady(30, 115, seq=7)
    store_readings(store, node_id, shifted(samples, start))
    write_points(influxdb, states_at(node_id, [start + at - START for at in beats(0, 115)]))
    [gap] = influx_report(influxdb, node_id, 120, start).gaps
    assert labels(gap) == ["seq-jump"]
    assert gap.evidence[0].detail == "1 readings missed by seq"


def test_a_server_outage_read_from_influxdb(store, influxdb, node_id):
    """No node_state points through a gap: the server was not running."""
    start = start_now()
    store_readings(store, node_id, shifted(steady(0, 20) + steady(60, 115, seq=6), start))
    states = [start + at - START for at in beats(0, 15) + beats(65, 115)]
    write_points(influxdb, states_at(node_id, states))
    [gap] = influx_report(influxdb, node_id, 120, start).gaps
    assert labels(gap) == ["server-down"]


def test_a_node_offline_with_the_server_up_read_from_influxdb(store, influxdb, node_id):
    """node_state points all through a gap, and no readings: the node was offline."""
    start = start_now()
    store_readings(store, node_id, shifted(steady(0, 20) + steady(60, 115, seq=6), start))
    write_points(influxdb, states_at(node_id, [start + at - START for at in beats(0, 115)]))
    [gap] = influx_report(influxdb, node_id, 120, start).gaps
    assert labels(gap) == ["node-offline"]


def test_rejects_inside_a_gap_read_from_influxdb(store, influxdb, node_id):
    """node_reject points in the gap are counted by reason there, and across the range."""
    start = start_now()
    store_readings(store, node_id, shifted(steady(0, 20) + steady(60, 115, seq=6), start))
    rejects = [(35, "bad_signature"), (36, "bad_signature"), (50, "replay"), (100, "duplicate")]
    write_points(
        influxdb,
        states_at(node_id, [start + at - START for at in beats(0, 115)])
        + [
            Point("node_reject")
            .tag("node", node_id)
            .tag("reason", reason)
            .field("count", 1)
            .time((start + at * S) * 1_000_000, WritePrecision.NS)
            for at, reason in rejects
        ],
    )
    result = influx_report(influxdb, node_id, 120, start)
    [rejected] = [e for e in result.gaps[0].evidence if e.label == "rejects"]
    assert rejected.detail == "bad_signature 2, replay 1"
    assert result.reject_totals == {"bad_signature": 2, "duplicate": 1, "replay": 1}


def test_a_reset_inside_a_gap_read_from_influxdb(store, influxdb, node_id):
    """A node_reset point in the gap, written by the store's own command, is a reset."""
    start = start_now()
    store_readings(store, node_id, shifted(steady(0, 20) + steady(60, 115, seq=6), start))
    write_points(
        influxdb,
        [
            Point("node_reset")
            .tag("node", node_id)
            .field("reason", "flash erased")
            .time(start + 40 * S, WritePrecision.MS)
        ],
    )
    [gap] = influx_report(influxdb, node_id, 120, start).gaps
    assert [e.detail for e in gap.evidence if e.label == "reset"] == ["flash erased"]


def test_the_edge_gaps_read_from_influxdb(store, influxdb, node_id):
    """The stretches before the first and after the last reading are gaps too."""
    start = start_now()
    store_readings(store, node_id, shifted(steady(40, 80), start))
    result = influx_report(influxdb, node_id, 120, start)
    assert [(g.start_ms, g.end_ms) for g in result.gaps] == [
        (start, start + 40 * S),
        (start + 80 * S, start + 120 * S),
    ]


def test_the_command_prints_the_report_and_writes_the_csv(store, influxdb, node_id, tmp_path):
    """gap-report reads the env file, prints the text, and with --csv saves the rows."""
    start = start_now()
    store_readings(store, node_id, shifted(steady(0, 20) + steady(60, 115, seq=6), start))
    env_file = influxdb.write_env(tmp_path / ".env")
    when = datetime.fromtimestamp(start / 1000, UTC)
    end = datetime.fromtimestamp((start + 120 * S) / 1000, UTC)
    csv_path = tmp_path / "gaps.csv"
    result = run_command(
        env_file,
        "gap-report",
        "--node",
        node_id,
        "--start",
        when.isoformat().replace("+00:00", "Z"),
        "--end",
        end.isoformat(),
        "--csv",
        str(csv_path),
    )
    assert result.returncode == 0, result.stderr
    assert "readings: 17 of 24 expected (70.83 %)" in result.stdout
    assert "gap 1:" in result.stdout
    with csv_path.open(newline="") as saved:
        assert len(list(csv.DictReader(saved))) == 1


@pytest.mark.parametrize(
    "arguments",
    [
        ["--end", "2026-11-23T00:00:00Z"],
        ["--start", "2026-11-20T00:00:00Z"],
        ["--start", "soon", "--end", "2026-11-23T00:00:00Z"],
        ["--start", "2026-11-23T00:00:00Z", "--end", "2026-11-20T00:00:00Z"],
        ["--start", "2026-11-20T00:00:00Z", "--end", "2026-11-23T00:00:00Z", "--node", "Node_1"],
    ],
)
def test_the_command_refuses_a_missing_or_bad_option(influxdb, tmp_path, arguments):
    """A missing --start or --end, a time that is not ISO 8601, an end not after
    the start, or a bad node id exits 2 before anything is read."""
    env_file = influxdb.write_env(tmp_path / ".env")
    result = run_command(env_file, "gap-report", *arguments)
    assert result.returncode == 2, result.stderr


def test_the_command_fails_loudly_when_influxdb_is_down(influxdb, tmp_path):
    """With InfluxDB out of reach the command exits 1 and says what it could not
    read and where, never a clean report."""
    env_file = influxdb.write_env(tmp_path / ".env", INFLUXDB_URL="http://localhost:9")
    result = run_command(
        env_file, "gap-report", "--start", "2026-11-20T00:00:00Z", "--end", "2026-11-20T01:00:00Z"
    )
    assert result.returncode == 1
    assert "could not read" in result.stderr
    assert "http://localhost:9" in result.stderr
    assert influxdb.token not in result.stderr
