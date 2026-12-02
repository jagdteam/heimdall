"""Tests of the live drone state inside the running server, with the real
broker, a real InfluxDB, the fake node, and the fake drone laptop: a signed
live drone feed gives a drone_altitude series corrected by the node while it
is ok, and a forged state is dropped with its reason. They need Docker;
conftest.py starts and removes the broker and InfluxDB."""

import time
from pathlib import Path

import pytest
from influxdb_client import InfluxDBClient

from heimdall_server.store import FAR_FUTURE
from tests.conftest import Broker, ServerProcess
from tests.fake_drone import FakeDrone
from tests.fake_node import FakeNode
from tests.influxdb_setup import InfluxDB
from tests.test_replay_with_broker import altitudes

DRONE_SUBSCRIBED = "subscribed to heimdall/v1/drone/+/state"


@pytest.fixture
def drone() -> FakeDrone:
    """The fake tello-01 laptop, whose public key the server is given."""
    return FakeDrone()


@pytest.fixture
def connected_drone(own_broker: Broker, drone: FakeDrone):
    """The fake laptop logged in to the broker as tello-01."""
    drone.connect(
        own_broker.host, own_broker.port, own_broker.ca_file, own_broker.passwords["tello-01"]
    )
    yield drone
    drone.disconnect()


def server_env(broker: Broker, node: FakeNode, drone: FakeDrone, influx_env, tmp_path: Path):
    """A .env for a server that knows the fake node and the fake laptop, with a 3 m ceiling."""
    key_file = tmp_path / "tello-01.pub"
    key_file.write_bytes(drone.public_key_pem())
    return broker.write_server_env(
        tmp_path / "server.env",
        node,
        **influx_env,
        DRONE_PUBLIC_KEY_PATH=str(key_file),
        CEILING_M="3.0",
        CEILING_ALERT_MARGIN_M="0.5",
    )


def fly(drone: FakeDrone) -> None:
    """A live made-up flight at 10 states a second: 3 s with the motors off,
    a takeoff, then 1 s climbing to 1 m by the barometer."""
    for tick in range(41):
        flying = tick > 30
        baro_m = 41.0 if tick > 32 else 40.0
        message = drone.sign(drone.state_body(int(flying) + tick // 35, baro_m, 100 * flying))
        drone.publish(message)
        time.sleep(0.1)


def test_a_signed_live_drone_feed_is_stored_corrected_while_the_node_is_ok(
    own_broker: Broker, influxdb: InfluxDB, influx_env, connected_drone, tmp_path
):
    """With the fake node ok, the live feed's every altitude is corrected and
    stored: 0 m at takeoff, then the 1 m barometer rise, 2 m below the ceiling."""
    node = FakeNode()
    env = server_env(own_broker, node, connected_drone, influx_env, tmp_path)
    started_ms = time.time_ns() // 1_000_000
    server = ServerProcess(env)
    try:
        server.wait_for(DRONE_SUBSCRIBED)
        server.wait_for("checking live drone state from tello-01")
        node.publish(
            own_broker.host,
            own_broker.port,
            own_broker.ca_file,
            own_broker.passwords["node-01"],
            node.next_reading(),
        )
        server.wait_for("acked ok")
        fly(connected_drone)
        server.wait_for("tello-01 took off", timeout=10)
        time.sleep(0.5)
    finally:
        assert server.stop() == 0
    stored = altitudes(influxdb, started_ms)
    assert len(stored) >= 5, stored
    assert all(point["corrected"] is True for point in stored)
    assert round(stored[0]["alt_m"], 3) == 0.0
    assert round(stored[-1]["alt_m"], 3) == 1.0
    assert round(stored[-1]["ceiling_margin_m"], 3) == 2.0
    assert all(point["ceiling_alert"] is False for point in stored)


def test_a_forged_live_drone_state_is_dropped_with_its_reason(
    own_broker: Broker, influx_env, connected_drone, tmp_path
):
    """A state signed by any key but the laptop's is dropped and logged as bad_signature."""
    env = server_env(own_broker, FakeNode(), connected_drone, influx_env, tmp_path)
    server = ServerProcess(env)
    try:
        server.wait_for(DRONE_SUBSCRIBED)
        forger = FakeDrone()
        connected_drone.publish(forger.sign(forger.state_body(0, 40.0, 0)))
        server.wait_for("dropped a drone state from tello-01: bad_signature")
    finally:
        assert server.stop() == 0


def unknown_rejects(influxdb: InfluxDB, since_ms: int) -> list:
    """Every node_reject for an unknown node from since_ms on, read straight from InfluxDB."""
    since = f"time(v: {since_ms * 1_000_000})"
    flux = (
        f'from(bucket: "{influxdb.bucket}") |> range(start: {since}, stop: {FAR_FUTURE}) '
        '|> filter(fn: (r) => r._measurement == "node_reject" and r.node == "unknown")'
    )
    with InfluxDBClient(url=influxdb.url, token=influxdb.token, org=influxdb.org) as client:
        return [record for table in client.query_api().query(flux) for record in table.records]


def test_a_run_without_a_drone_key_after_one_with_it_ignores_drone_state(
    own_broker: Broker, influxdb: InfluxDB, influx_env, connected_drone, tmp_path
):
    """The broker keeps the server's session, and with it the drone state
    subscription, across runs. A run without DRONE_PUBLIC_KEY_PATH after one
    with it unsubscribes, and a drone state sent then is never stored as a
    node_reject, while the node's readings are still acked."""
    node = FakeNode()
    with_key = ServerProcess(server_env(own_broker, node, connected_drone, influx_env, tmp_path))
    try:
        with_key.wait_for(DRONE_SUBSCRIBED)
    finally:
        assert with_key.stop() == 0
    started_ms = time.time_ns() // 1_000_000
    without = own_broker.write_server_env(tmp_path / "server.env", node, **influx_env)
    server = ServerProcess(without)
    try:
        server.wait_for("subscribed to heimdall/v1/node/+/reading")
        connected_drone.publish(connected_drone.sign(connected_drone.state_body(0, 40.0, 0)))
        password = own_broker.passwords["node-01"]
        node.publish(
            own_broker.host, own_broker.port, own_broker.ca_file, password, node.next_reading()
        )
        server.wait_for("acked ok")
        time.sleep(1)
    finally:
        assert server.stop() == 0
    assert not any("dropped" in line for line in server.lines), server.lines
    assert unknown_rejects(influxdb, started_ms) == []
