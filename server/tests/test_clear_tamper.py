"""Tests of the held tamper against the test InfluxDB (ADR 0006): the
operator's clear-tamper command, run as server/README.md says, records the
clear; the server reads the hold back at start; and a node that said tamper
and was then re-armed is not ok until the operator clears it. They need
Docker; conftest.py starts and removes InfluxDB."""

import time

from heimdall_server.settings import InfluxSettings
from heimdall_server.state import NodeState
from heimdall_server.store import NodePosition, Store, now_ms
from tests.check_helpers import body, signed
from tests.fake_node import FakeNode
from tests.influxdb_setup import reading
from tests.test_pipeline import Bench
from tests.test_reset_node import run_command


def position(influxdb, node: str) -> NodePosition:
    """Reads the node's position back from the test InfluxDB."""
    with Store(InfluxSettings.from_env(influxdb.env())) as store:
        return store.position(node)


def test_clear_tamper_records_the_clear(influxdb, node_id, tmp_path):
    """clear-tamper writes a node_tamper_clear point for the node now and
    says so; it needs only the InfluxDB settings, not the broker's."""
    env_file = influxdb.write_env(tmp_path / ".env")
    before = time.time_ns() // 1_000_000
    result = run_command(env_file, "clear-tamper", node_id, "--reason", "checked the mount")
    assert result.returncode == 0, result.stderr
    assert f"cleared tamper on {node_id} at " in result.stdout
    cleared_ms = position(influxdb, node_id).tamper_cleared_ms
    assert cleared_ms is not None
    assert before <= cleared_ms <= time.time_ns() // 1_000_000


def test_clear_tamper_fails_loudly_when_influxdb_is_down(influxdb, node_id, tmp_path):
    """With InfluxDB out of reach, clear-tamper exits 1 and says what it could
    not write, so an operator never thinks a hold was cleared when it was not."""
    env_file = influxdb.write_env(tmp_path / ".env", INFLUXDB_URL="http://localhost:9")
    result = run_command(env_file, "clear-tamper", node_id, "--reason", "checked")
    assert result.returncode == 1
    assert f"could not write node_tamper_clear {node_id} to InfluxDB" in result.stderr
    assert influxdb.token not in result.stderr


def test_position_reads_back_the_first_tamper_since_the_newest_clear(store, node_id):
    """The hold starts at the first reading that says tamper; a clear ends it,
    and only a tamper reading taken after the clear starts a new one."""
    start = now_ms() - 60_000
    store.write_reading(reading(node_id, seq=1, ts=start))
    store.write_reading(reading(node_id, seq=2, ts=start + 5_000, tamper=True))
    store.write_reading(reading(node_id, seq=3, ts=start + 10_000, tamper=True))
    store.write_reading(reading(node_id, seq=4, ts=start + 15_000))
    assert store.position(node_id).tamper_since_ms == start + 5_000
    cleared_ms = store.write_tamper_clear(node_id, "checked the mount")
    assert store.position(node_id).tamper_since_ms is None
    assert store.position(node_id).tamper_cleared_ms == cleared_ms
    store.write_reading(reading(node_id, seq=5, ts=cleared_ms + 1_000, tamper=True))
    assert store.position(node_id).tamper_since_ms == cleared_ms + 1_000


def test_a_reset_does_not_clear_the_hold(store, node_id):
    """A node_reset, for a flash erase, starts the replay checks over but
    leaves the hold: only clear-tamper ends it."""
    store.write_reading(reading(node_id, seq=1, ts=now_ms() - 10_000, tamper=True))
    store.write_reset(node_id, "flash erased")
    held = store.position(node_id)
    assert held.newest is None
    assert held.tamper_since_ms is not None


def test_a_re_armed_node_is_not_ok_until_the_operator_clears_it(store, node_id):
    """The ticket's case end to end: the node says tamper, the button re-arms
    it, and the server still says tamper, before and after a restart. Only
    after the operator's clear and a restart is the node ok again."""
    node = FakeNode(node_id=node_id)
    first = Bench(store, node)
    first.handle(signed(node, body(node, tamper=True)))
    first.handle(signed(node, body(node)))
    assert first.nodes.state(node_id, now_ms()) == NodeState.TAMPER
    restarted = Bench(store, node)
    restarted.handle(signed(node, body(node)))
    assert restarted.nodes.state(node_id, now_ms()) == NodeState.TAMPER
    store.write_tamper_clear(node_id, "checked the mount")
    cleared = Bench(store, node)
    cleared.handle(signed(node, body(node)))
    assert cleared.nodes.state(node_id, now_ms()) == NodeState.OK
