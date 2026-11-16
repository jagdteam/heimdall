"""Tests for the drone's points in InfluxDB, against a real InfluxDB from
infra/ with the server's own token: drone_state and drone_altitude land as
docs/data-schema.md (InfluxDB) lays them out, each field with a fixed type.
They need Docker; conftest.py starts and removes InfluxDB."""

import secrets
import time
from datetime import UTC, datetime

import pytest
from influxdb_client import InfluxDBClient

from heimdall_server.altitude import Altitude, DroneState
from heimdall_server.settings import InfluxSettings
from heimdall_server.store import FAR_FUTURE, Store
from tests.influxdb_setup import InfluxDB


@pytest.fixture
def drone_id() -> str:
    """A drone id no other test uses, so tests sharing InfluxDB never see each other's points."""
    return f"tello-{secrets.token_hex(4)}"


@pytest.fixture
def store(influxdb: InfluxDB):
    """A store on the test InfluxDB, with the server's token, closed after the test."""
    with Store(InfluxSettings.from_env(influxdb.env())) as opened:
        yield opened


def stored(influxdb: InfluxDB, measurement: str, drone: str) -> list[dict]:
    """Every point of the measurement for the drone, read straight from InfluxDB:
    one dict per point, its time under "_time" and each field under its name."""
    flux = (
        f'from(bucket: "{influxdb.bucket}") |> range(start: 0, stop: {FAR_FUTURE}) '
        f'|> filter(fn: (r) => r._measurement == "{measurement}" and r.drone == "{drone}")'
    )
    points: dict[datetime, dict] = {}
    with InfluxDBClient(url=influxdb.url, token=influxdb.token, org=influxdb.org) as client:
        for table in client.query_api().query(flux):
            for record in table.records:
                point = points.setdefault(record.get_time(), {"_time": record.get_time()})
                point[record.get_field()] = record.get_value()
    return list(points.values())


def ms_ago(seconds: int) -> int:
    """UTC milliseconds the given number of seconds ago."""
    return time.time_ns() // 1_000_000 - seconds * 1000


def test_drone_state_is_stored_as_the_schema_lays_it_out(store, influxdb, drone_id):
    """One drone_state point at the state's ts, tagged with the drone, the
    barometer as a float and the rest as integers."""
    ts = ms_ago(60)
    store.write_drone_state(
        DroneState(drone=drone_id, ts=ts, baro_m=44, h_cm=10, tof_cm=26, bat_pct=80, motor_s=1)
    )
    [point] = stored(influxdb, "drone_state", drone_id)
    assert point["_time"] == datetime.fromtimestamp(ts / 1000, UTC)
    assert point["baro_m"] == 44.0 and isinstance(point["baro_m"], float)
    assert (point["h_cm"], point["tof_cm"], point["bat_pct"], point["motor_s"]) == (10, 26, 80, 1)
    assert isinstance(point["h_cm"], int)


def test_drone_altitude_is_stored_as_the_schema_lays_it_out(store, influxdb, drone_id):
    """One drone_altitude point with alt_m and ceiling_margin_m as floats, and
    corrected and ceiling_alert as true or false."""
    ts = ms_ago(30)
    altitude = Altitude(alt_m=2, corrected=True, ceiling_margin_m=1, ceiling_alert=False)
    store.write_drone_altitude(drone_id, ts, altitude)
    [point] = stored(influxdb, "drone_altitude", drone_id)
    assert point["_time"] == datetime.fromtimestamp(ts / 1000, UTC)
    assert point["alt_m"] == 2.0 and isinstance(point["alt_m"], float)
    assert point["ceiling_margin_m"] == 1.0 and isinstance(point["ceiling_margin_m"], float)
    assert point["corrected"] is True
    assert point["ceiling_alert"] is False
