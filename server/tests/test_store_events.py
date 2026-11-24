"""Tests for the store's node_reject and node_state writes against the test
InfluxDB: each lands as docs/data-schema.md (InfluxDB) lays it out, and a
store that cannot write says so with what and where."""

import time
from datetime import UTC, datetime

import pytest

from heimdall_server.settings import InfluxSettings
from heimdall_server.store import Store, StoreError
from tests.influxdb_setup import now_ms, query, stored_points


def test_reject_is_stored_with_its_node_and_reason(store, influxdb, node_id):
    """A dropped message becomes one node_reject point tagged with the node and
    the reason, with count = 1, at the time it was received."""
    before = datetime.now(UTC)
    store.write_reject(node_id, "bad_signature")
    [point] = stored_points(influxdb, "node_reject", node_id)
    assert before <= point.pop("_time") <= datetime.now(UTC)
    assert point == {"node": node_id, "count": 1}
    assert reasons(influxdb, node_id) == ["bad_signature"]


def test_two_rejects_in_a_row_are_both_counted(store, influxdb, node_id):
    """Two drops for the same reason moments apart stay two points: they are
    timed to the nanosecond, so one never overwrites the other and the count
    on the dashboard is right."""
    store.write_reject(node_id, "bad_signature")
    store.write_reject(node_id, "bad_signature")
    assert reasons(influxdb, node_id) == ["bad_signature", "bad_signature"]


def test_a_message_from_an_unknown_node_is_stored_under_unknown(store, influxdb):
    """The schema tags a message whose node has no key as node "unknown", so a
    stream of made-up ids cannot grow the number of series."""
    store.write_reject("unknown", "unknown_id")
    assert "unknown_id" in reasons(influxdb, "unknown")


def test_node_state_is_stored_with_its_age(store, influxdb, node_id):
    """Node state becomes one node_state point with the state and the age of
    the newest accepted reading in seconds, as a float."""
    store.write_state(node_id, "stale", 17)
    [point] = stored_points(influxdb, "node_state", node_id)
    point.pop("_time")
    assert point == {"node": node_id, "state": "stale", "age_s": 17.0}
    assert type(point["age_s"]) is float


def test_a_node_with_no_reading_yet_has_its_state_stored_without_an_age(store, influxdb, node_id):
    """A node the server has had no reading from since it started is stale
    with no age to give, so age_s is left out, as a null tilt_deg is."""
    store.write_state(node_id, "stale", None)
    [point] = stored_points(influxdb, "node_state", node_id)
    point.pop("_time")
    assert point == {"node": node_id, "state": "stale"}


def test_reject_and_state_writes_fail_loudly(influxdb, node_id):
    """With InfluxDB out of reach, both writes raise StoreError naming what and
    where, never a silent success."""
    unreachable = InfluxSettings.from_env(influxdb.env(INFLUXDB_URL="http://localhost:9"))
    with Store(unreachable) as down:
        with pytest.raises(StoreError, match=f"node_reject {node_id} bad_time .*localhost:9"):
            down.write_reject(node_id, "bad_time")
        with pytest.raises(StoreError, match=f"node_state {node_id} .*localhost:9"):
            down.write_state(node_id, "ok", 2)


def test_position_brings_back_the_newest_drop_that_counts(store, node_id):
    """At start the server reads back when the node's newest drop was, by the
    server clock, so a restart does not end its 60 s of rejecting. A duplicate
    never makes a node rejecting, so a later one does not count, and neither
    does another node's drop."""
    assert store.position(node_id).last_drop_ms is None
    before = now_ms()
    store.write_reject(node_id, "bad_signature")
    after = now_ms()
    store.write_reject(node_id, "duplicate")
    store.write_reject(f"{node_id}-b", "malformed")
    last_drop_ms = store.position(node_id).last_drop_ms
    assert last_drop_ms is not None
    assert before <= last_drop_ms <= after


def test_the_newest_of_several_drops_is_brought_back(store, node_id):
    """With drops for two reasons, the newest of them all is the one that counts."""
    store.write_reject(node_id, "malformed")
    time.sleep(0.01)
    before = now_ms()
    store.write_reject(node_id, "bad_time")
    store.write_reject(node_id, "duplicate")
    assert store.position(node_id).last_drop_ms >= before


def test_a_drop_before_the_latest_reset_does_not_count(store, node_id):
    """A drop from before a reset belongs to the board before the flash
    erase, so the reset node does not start out rejecting."""
    store.write_reject(node_id, "bad_signature")
    time.sleep(0.01)
    store.write_reset(node_id, "reflashed")
    assert store.position(node_id).last_drop_ms is None


def reasons(influxdb, node: str) -> list[str]:
    """The reason tag of every node_reject point for the node, read straight
    from InfluxDB, oldest first."""
    return [record.values["reason"] for record in query(influxdb, "node_reject", node)]
