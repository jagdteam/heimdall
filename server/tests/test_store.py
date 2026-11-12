"""Tests for the InfluxDB store against a real InfluxDB from infra/, logged in
with the server's own token made as infra/README.md says: each point lands as
docs/data-schema.md (InfluxDB) lays it out, the read-back finds where a node
left off, and a store that cannot write says so with context. They need Docker;
conftest.py starts and removes InfluxDB."""

import time
from datetime import UTC, datetime

import pytest
from influxdb_client import InfluxDBClient

from heimdall_server.settings import InfluxSettings
from heimdall_server.store import NodePosition, Reading, Store, StoreError
from tests.influxdb_setup import InfluxDB


def now_ms() -> int:
    """The time now in UTC milliseconds since the epoch, as readings carry it."""
    return time.time_ns() // 1_000_000


def reading(node: str, boot: int = 3, seq: int = 51204, ts: int | None = None, **changes):
    """An accepted reading for the given node with the schema example's values,
    taken a minute ago unless ts says otherwise, with the given fields changed."""
    values = {
        "node": node,
        "boot": boot,
        "seq": seq,
        "ts": now_ms() - 60_000 if ts is None else ts,
        "up_ms": 9_015_000,
        "p_hpa": 1009.842,
        "temp_c": 21.63,
        "tilt_deg": 0.2,
        "armed": True,
        "tamper": False,
        "jws": "eyJhbGciOiJFUzI1NiJ9.e30.c2lnbmF0dXJl",
    }
    values.update(changes)
    return Reading(**values)


@pytest.fixture
def store(influxdb: InfluxDB):
    """A store on the test InfluxDB, with the server's token, closed after the test."""
    with Store(InfluxSettings.from_env(influxdb.env())) as opened:
        yield opened


def stored_points(influxdb: InfluxDB, measurement: str, node: str) -> list[dict]:
    """Every point of the measurement for the node, read straight from InfluxDB
    and not through the store: one dict per point, its time under "_time" and
    each field under its name with the type InfluxDB keeps it as."""
    flux = (
        f'from(bucket: "{influxdb.bucket}") |> range(start: 0) '
        f'|> filter(fn: (r) => r._measurement == "{measurement}" and r.node == "{node}")'
    )
    points: dict[datetime, dict] = {}
    with InfluxDBClient(url=influxdb.url, token=influxdb.token, org=influxdb.org) as client:
        for table in client.query_api().query(flux):
            for record in table.records:
                point = points.setdefault(record.get_time(), {"_time": record.get_time()})
                point[record.get_field()] = record.get_value()
                point.update({key: record.values[key] for key in record.values if key == "node"})
    return list(points.values())


def test_reading_is_stored_as_the_schema_lays_it_out(store, influxdb, node_id):
    """A reading becomes one node_reading point tagged with its node, at its ts,
    with every field under its schema name and type: decimals as floats,
    counters as integers, flags as booleans, and the whole signed message as jws."""
    ts = now_ms() - 30_000
    store.write_reading(reading(node_id, ts=ts))
    [point] = stored_points(influxdb, "node_reading", node_id)
    assert point.pop("_time") == datetime.fromtimestamp(ts / 1000, UTC)
    assert point == {
        "node": node_id,
        "p_hpa": 1009.842,
        "temp_c": 21.63,
        "tilt_deg": 0.2,
        "armed": True,
        "tamper": False,
        "boot": 3,
        "seq": 51204,
        "up_ms": 9_015_000,
        "jws": "eyJhbGciOiJFUzI1NiJ9.e30.c2lnbmF0dXJl",
    }
    types = {name: type(value) for name, value in point.items()}
    assert types == {
        "node": str,
        "p_hpa": float,
        "temp_c": float,
        "tilt_deg": float,
        "armed": bool,
        "tamper": bool,
        "boot": int,
        "seq": int,
        "up_ms": int,
        "jws": str,
    }


def test_null_tilt_is_left_out(store, influxdb, node_id):
    """A reading from an unarmed node, tilt_deg null, has no tilt_deg field at all."""
    store.write_reading(reading(node_id, tilt_deg=None, armed=False))
    [point] = stored_points(influxdb, "node_reading", node_id)
    assert "tilt_deg" not in point
    assert point["armed"] is False


def test_whole_number_values_still_store_as_floats(store, influxdb, node_id):
    """A pressure or temperature that happens to be whole, as JSON may send 1010
    for 1010.000, still stores as a float, so it never clashes with the field's
    type and gets refused."""
    store.write_reading(reading(node_id, seq=1, p_hpa=1010, temp_c=21, tilt_deg=0))
    store.write_reading(reading(node_id, seq=2))
    points = stored_points(influxdb, "node_reading", node_id)
    assert [type(point["p_hpa"]) for point in points] == [float, float]
    assert [type(point["temp_c"]) for point in points] == [float, float]
    assert [type(point["tilt_deg"]) for point in points] == [float, float]


@pytest.mark.parametrize(
    "changes",
    [
        {"p_hpa": float("nan")},
        {"temp_c": float("inf")},
        {"tilt_deg": float("-inf")},
        {"p_hpa": "1009.842"},
        {"temp_c": True},
        {"seq": 3.7},
        {"boot": True},
        {"ts": "1763000000000"},
        {"up_ms": None},
        {"armed": "false"},
        {"tamper": 0},
        {"node": None},
        {"jws": b"eyJ"},
    ],
)
def test_a_reading_with_a_value_of_the_wrong_kind_is_refused(changes):
    """A reading with a value the schema does not allow is refused by field
    name, so it is never stored with that field quietly changed: InfluxDB skips
    a NaN or infinite field without a word, and a cast would turn "false" into
    True and 3.7 into 3."""
    [field] = changes
    with pytest.raises(ValueError, match=f"^{field} "):
        reading(**{"node": "node-01", **changes})


def test_reset_is_stored_as_the_schema_lays_it_out(store, influxdb, node_id):
    """An operator reset becomes one node_reset point tagged with its node, with
    the reason, at the time it was made, which write_reset returns."""
    at = store.write_reset(node_id, "flash erased")
    [point] = stored_points(influxdb, "node_reset", node_id)
    assert point == {
        "_time": datetime.fromtimestamp(at / 1000, UTC),
        "node": node_id,
        "reason": "flash erased",
    }
    assert abs(at - now_ms()) < 5_000


def test_position_of_a_new_node_is_empty(store, node_id):
    """A node with no readings and no reset has no last accepted reading and no reset."""
    assert store.position(node_id) == NodePosition(last=None, reset_ms=None)


def test_position_is_the_highest_boot_and_seq(store, node_id):
    """The last accepted (boot, seq) is the highest, boot first, then seq, not
    the newest by time: a node whose clock jumped back still counts on."""
    start = now_ms() - 600_000
    store.write_reading(reading(node_id, boot=1, seq=9, ts=start))
    store.write_reading(reading(node_id, boot=2, seq=0, ts=start + 5_000))
    store.write_reading(reading(node_id, boot=2, seq=3, ts=start - 300_000))
    store.write_reading(reading(node_id, boot=1, seq=40, ts=start + 10_000))
    assert store.position(node_id) == NodePosition(last=(2, 3), reset_ms=None)


def test_position_counts_only_readings_after_the_latest_reset(store, node_id):
    """After a reset, only readings newer than it count, so a node whose flash
    was erased starts over at boot 1; the reset's time comes back too, for the
    replay check."""
    store.write_reading(reading(node_id, boot=7, seq=500, ts=now_ms() - 120_000))
    reset_at = store.write_reset(node_id, "flash erased")
    assert store.position(node_id) == NodePosition(last=None, reset_ms=reset_at)
    store.write_reading(reading(node_id, boot=1, seq=0, ts=reset_at + 1))
    store.write_reading(reading(node_id, boot=1, seq=1, ts=reset_at + 5_000))
    assert store.position(node_id) == NodePosition(last=(1, 1), reset_ms=reset_at)


def test_position_counts_a_reading_stamped_ahead_of_the_clock(store, node_id):
    """A reading from a node whose clock runs up to 60 s fast, which the server
    accepts, still counts in the read-back, so a restart cannot reopen its replay."""
    store.write_reading(reading(node_id, boot=5, seq=1, ts=now_ms() - 5_000))
    store.write_reading(reading(node_id, boot=5, seq=2, ts=now_ms() + 55_000))
    assert store.position(node_id) == NodePosition(last=(5, 2), reset_ms=None)


def test_only_the_latest_reset_counts(store, node_id):
    """With two resets, readings between them no longer count."""
    store.write_reset(node_id, "first erase")
    store.write_reading(reading(node_id, boot=1, seq=4, ts=now_ms()))
    time.sleep(0.01)
    second = store.write_reset(node_id, "second erase")
    assert store.position(node_id) == NodePosition(last=None, reset_ms=second)


def test_positions_of_two_nodes_stay_apart(store, node_id):
    """One node's readings and resets never move another node's position."""
    other = f"{node_id}-b"
    store.write_reading(reading(node_id, boot=2, seq=8))
    store.write_reset(other, "flash erased")
    assert store.position(node_id) == NodePosition(last=(2, 8), reset_ms=None)
    assert store.position(other).last is None


def test_unreachable_influxdb_raises_with_context(influxdb, node_id):
    """When InfluxDB cannot be reached, writing a reading raises StoreError
    naming the reading and where InfluxDB was expected, and never the token."""
    settings = InfluxSettings.from_env(influxdb.env(INFLUXDB_URL="http://localhost:9"))
    with Store(settings) as unreachable, pytest.raises(StoreError) as raised:
        unreachable.write_reading(reading(node_id, boot=3, seq=51204))
    message = str(raised.value)
    assert f"node_reading {node_id} boot 3 seq 51204" in message
    assert "http://localhost:9" in message
    assert influxdb.token not in message


def test_refused_token_raises_with_context(influxdb, node_id):
    """A token InfluxDB refuses makes every store call raise StoreError, never
    a silent success, and the message never shows the token."""
    wrong = "wrong-" + influxdb.token[6:]
    with Store(InfluxSettings.from_env(influxdb.env(INFLUXDB_TOKEN=wrong))) as refused:
        for call in (
            lambda: refused.write_reading(reading(node_id)),
            lambda: refused.write_reset(node_id, "flash erased"),
            lambda: refused.position(node_id),
        ):
            with pytest.raises(StoreError) as raised:
                call()
            assert "401" in str(raised.value)
            assert wrong not in str(raised.value)


@pytest.mark.parametrize(
    "hostile",
    ['x" or r.node != "', 'x\\" or true or "', "${r.node}"],
)
def test_a_hostile_node_id_cannot_change_the_query(store, node_id, hostile):
    """A node id written to break out of its Flux string reads as that literal
    id, so it finds nothing and never another node's readings or resets. Each
    one, left unescaped, would match every node: by closing the string, by
    escaping its closing quote, or by interpolating the row's own node."""
    store.write_reading(reading(node_id, boot=4, seq=2))
    store.write_reset(node_id, "flash erased")
    assert store.position(hostile) == NodePosition(last=None, reset_ms=None)
