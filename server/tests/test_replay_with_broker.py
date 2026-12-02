"""Tests of the flight replay inside the running server, with the real broker,
a real InfluxDB, and the fake node: the replayed drone's altitude is corrected
with the node's live pressure and stored, as the dashboard reads it. They need
Docker; conftest.py starts and removes the broker and InfluxDB."""

import json
import time
from pathlib import Path

from influxdb_client import InfluxDBClient

from heimdall_server.store import FAR_FUTURE
from tests.conftest import Broker, ServerProcess
from tests.fake_node import FakeNode
from tests.influxdb_setup import InfluxDB

SUBSCRIBED = "subscribed to heimdall/v1/node/+/reading"


def write_flight(path: Path) -> Path:
    """A short made-up flight in Gjallarhorn's log format: 4 s on the ground,
    a takeoff, then 2 s hovering 1 m up by the barometer."""
    lines = []
    for ms in range(0, 6100, 100):
        flying = ms > 4000
        state = {
            "ms": ms,
            "type": "state",
            "baro": 41.0 if ms > 4100 else 40.0,
            "h": 100 if ms > 4100 else 0,
            "tof": 110 if ms > 4100 else 10,
            "bat": 80,
            "time": (1 if ms < 5100 else 2) if flying else 0,
        }
        lines.append(json.dumps(state))
    path.write_text("\n".join(lines) + "\n")
    return path


def altitudes(influxdb: InfluxDB, since_ms: int = 0) -> list[dict]:
    """Every tello-01 drone_altitude point from since_ms on, oldest first, read
    straight from InfluxDB. Tests that share InfluxDB pass when they started,
    since every drone test stores as tello-01."""
    since = f"time(v: {since_ms * 1_000_000})"
    flux = (
        f'from(bucket: "{influxdb.bucket}") |> range(start: {since}, stop: {FAR_FUTURE}) '
        '|> filter(fn: (r) => r._measurement == "drone_altitude" and r.drone == "tello-01") '
        '|> pivot(rowKey: ["_time"], columnKey: ["_field"], valueColumn: "_value") '
        '|> sort(columns: ["_time"])'
    )
    with InfluxDBClient(url=influxdb.url, token=influxdb.token, org=influxdb.org) as client:
        return [record.values for table in client.query_api().query(flux) for record in table]


def test_a_replayed_flight_is_corrected_with_the_live_node_and_stored(
    own_broker: Broker, influxdb: InfluxDB, influx_env: dict[str, str], tmp_path
):
    """With the fake node's fresh, armed reading accepted before takeoff, every
    replayed altitude is corrected by the node and lands in InfluxDB: 0 m at
    takeoff, then the 1 m barometer rise, 2 m below a 3 m ceiling."""
    node = FakeNode()
    env = own_broker.write_server_env(
        tmp_path / "server.env",
        node,
        **influx_env,
        CEILING_M="3.0",
        CEILING_ALERT_MARGIN_M="0.5",
    )
    flight = write_flight(tmp_path / "flight.jsonl")
    started_ms = time.time_ns() // 1_000_000
    server = ServerProcess(env, "--replay-flight", str(flight))
    try:
        server.wait_for(SUBSCRIBED)
        node.publish(
            own_broker.host,
            own_broker.port,
            own_broker.ca_file,
            own_broker.passwords["node-01"],
            node.next_reading(),
        )
        server.wait_for("acked ok")
        server.wait_for("tello-01 took off", timeout=10)
        line = server.wait_for("replayed 61 states of tello-01", timeout=10)
        assert "0 with the ceiling alert on" in line
    finally:
        assert server.stop() == 0
    stored = altitudes(influxdb, started_ms)
    assert stored, "no drone_altitude points were stored"
    assert all(point["corrected"] is True for point in stored)
    assert round(stored[0]["alt_m"], 3) == 0.0
    assert round(stored[-1]["alt_m"], 3) == 1.0
    assert round(stored[-1]["ceiling_margin_m"], 3) == 2.0


def test_a_replay_without_the_ceiling_setting_stops_the_server_by_name(
    broker: Broker, influxdb: InfluxDB, tmp_path
):
    """Replaying needs CEILING_M; without it the server refuses to start, naming it."""
    env = broker.write_server_env(tmp_path / "server.env", FakeNode(), **influxdb.env())
    flight = write_flight(tmp_path / "flight.jsonl")
    server = ServerProcess(env, "--replay-flight", str(flight))
    assert server.wait_for_exit() == 1
    server.wait_for("CEILING_M is missing")
