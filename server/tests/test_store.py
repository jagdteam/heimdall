"""Tests for the InfluxDB store against a real InfluxDB from infra/, logged in
with the server's own token made as infra/README.md says: each point lands as
docs/data-schema.md (InfluxDB) lays it out, the read-back finds where a node
left off, and a store that cannot write says so with context. They need Docker;
conftest.py starts and removes InfluxDB."""

import time
from datetime import UTC, datetime, timedelta

import pytest
from influxdb_client import InfluxDBClient, Point, WritePrecision
from influxdb_client.client.write_api import SYNCHRONOUS

from heimdall_server.settings import InfluxSettings
from heimdall_server.store import NodePosition, Store, StoreError
from tests.influxdb_setup import now_ms, query, reading, stored_points


def test_reading_is_stored_as_the_schema_lays_it_out(store, influxdb, node_id):
    """A reading becomes one node_reading point tagged with its node, at its ts
    with its seq in the nanoseconds below it (seq 51204 is 51.204 µs, which
    Python's datetime keeps to the microsecond), with every field under its
    schema name and type: decimals as floats, counters as integers, flags as
    booleans, and the whole signed message as jws."""
    ts = now_ms() - 30_000
    store.write_reading(reading(node_id, ts=ts))
    [point] = stored_points(influxdb, "node_reading", node_id)
    assert point.pop("_time") == datetime.fromtimestamp(ts / 1000, UTC) + timedelta(microseconds=51)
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


def test_two_readings_in_the_same_millisecond_are_both_kept(store, influxdb, node_id):
    """Two accepted readings with the same ts, as after a clock step back, stay
    two points, each with its own jws: InfluxDB keeps one point per time, so the
    second must not overwrite the first. Counted by jws record, since Python's
    datetimes stop at microseconds and the two points sit 1 ns apart."""
    ts = now_ms() - 30_000
    store.write_reading(reading(node_id, seq=7, ts=ts, jws="first.e30.c2ln"))
    store.write_reading(reading(node_id, seq=8, ts=ts, jws="second.e30.c2ln"))
    jws = [
        r.get_value() for r in query(influxdb, "node_reading", node_id) if r.get_field() == "jws"
    ]
    assert sorted(jws) == ["first.e30.c2ln", "second.e30.c2ln"]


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
        # A whole number too large for a float: JSON allows it, and no float can hold it.
        {"p_hpa": 10**400},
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
    assert store.position(node_id).last == (2, 3)


def test_position_counts_only_readings_after_the_latest_reset(store, node_id):
    """After a reset, only readings newer than it count, so a node whose flash
    was erased starts over at boot 1; the reset's time comes back too, for the
    replay check."""
    store.write_reading(reading(node_id, boot=7, seq=500, ts=now_ms() - 120_000))
    reset_at = store.write_reset(node_id, "flash erased")
    assert store.position(node_id) == NodePosition(last=None, reset_ms=reset_at)
    store.write_reading(reading(node_id, boot=1, seq=0, ts=reset_at + 1))
    store.write_reading(reading(node_id, boot=1, seq=1, ts=reset_at + 5_000))
    assert store.position(node_id).last == (1, 1)
    assert store.position(node_id).reset_ms == reset_at


def test_position_counts_a_reading_stamped_ahead_of_the_clock(store, node_id):
    """A reading from a node whose clock runs up to 60 s fast, which the server
    accepts, still counts in the read-back, so a restart cannot reopen its replay."""
    store.write_reading(reading(node_id, boot=5, seq=1, ts=now_ms() - 5_000))
    store.write_reading(reading(node_id, boot=5, seq=2, ts=now_ms() + 55_000))
    assert store.position(node_id).last == (5, 2)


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
    assert store.position(node_id).last == (2, 8)
    assert store.position(other).last is None


def test_position_brings_back_the_newest_reading_whole(store, node_id):
    """The reading with the highest (boot, seq) since the latest reset comes
    back with every field and its ts to the millisecond, so a restarted server
    knows the newest reading's age, tamper, armed, and pressure."""
    newest = reading(node_id, boot=2, seq=3, ts=now_ms() - 300_000, tamper=True, tilt_deg=None)
    store.write_reading(reading(node_id, boot=1, seq=9, ts=now_ms() - 5_000))
    store.write_reading(newest)
    position = store.position(node_id)
    assert position.newest == newest
    assert position.last == (2, 3)


def test_position_tells_two_readings_in_one_millisecond_apart(store, node_id):
    """The newest reading is fetched by its millisecond and its (boot, seq),
    so a reading stored in the same millisecond, as after the node's clock
    steps back, never comes back in its place."""
    at = now_ms() - 30_000
    store.write_reading(reading(node_id, boot=2, seq=6, ts=at, tamper=True))
    newest = reading(node_id, boot=2, seq=7, ts=at, tamper=False)
    store.write_reading(newest)
    assert store.position(node_id).newest == newest


def test_a_stored_reading_missing_a_field_raises_store_error_naming_the_node(
    store, influxdb, node_id
):
    """A newest reading that lacks fields (here all but boot and seq) raises
    StoreError naming the node, which the server's retries catch, never a bare
    ValueError that would stop the server at every start."""
    point = Point("node_reading").tag("node", node_id).field("boot", 1).field("seq", 1)
    with InfluxDBClient(url=influxdb.url, token=influxdb.token, org=influxdb.org) as client:
        client.write_api(write_options=SYNCHRONOUS).write(
            bucket=influxdb.bucket, record=point.time(now_ms() - 10_000, WritePrecision.MS)
        )
    with pytest.raises(StoreError) as raised:
        store.position(node_id)
    assert node_id in str(raised.value)


def test_position_has_no_newest_reading_from_before_the_latest_reset(store, node_id):
    """A reading from before the latest reset is not the newest, as it is not the last accepted."""
    store.write_reading(reading(node_id, boot=7, seq=500, ts=now_ms() - 120_000))
    store.write_reset(node_id, "flash erased")
    assert store.position(node_id).newest is None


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


def test_the_test_helpers_see_a_reading_stamped_ahead_of_influxdbs_clock(store, influxdb, node_id):
    """The checks accept a reading up to 60 s ahead of the server's clock, so
    the helpers that read points back must too, or a test fails whenever
    InfluxDB's clock runs a little behind the host's."""
    store.write_reading(reading(node_id, ts=now_ms() + 30_000))
    assert len(stored_points(influxdb, "node_reading", node_id)) == 1


def test_what_moved_out_of_the_store_is_still_importable_from_it():
    """Code that imports these from the store, as the drone state checks do,
    keeps working after they moved to reading_fields.py and readback.py."""
    from heimdall_server.store import EPOCH, ONE_MS, NodePosition, flux_string, is_finite

    assert is_finite(1.5) and not is_finite(float("nan"))
    assert (EPOCH + ONE_MS).timestamp() == 0.001
    assert NodePosition(last=None, reset_ms=None).newest is None
    assert flux_string('a"b') == '"a\\"b"'
