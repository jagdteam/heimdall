"""Tests of the held tamper against the test InfluxDB (ADR 0006): the
operator's clear-tamper command, run as server/README.md says, records the
clear; the server reads the hold back at start; and a node that said tamper
and was then re-armed is not ok until the operator clears it. They need
Docker; conftest.py starts and removes InfluxDB."""

import getpass
import time

from heimdall_server.handling import NodeStates
from heimdall_server.settings import InfluxSettings
from heimdall_server.state import NodeState
from heimdall_server.store import NodePosition, Store, now_ms
from tests.check_helpers import body, signed
from tests.fake_node import FakeNode
from tests.influxdb_setup import reading, stored_points
from tests.test_pipeline import Bench
from tests.test_reset_node import run_command

# The reason every clear-tamper run here gives.
WHY = ("--reason", "checked the mount")


def clear_env(influxdb, tmp_path, node: str, **changes: str):
    """A .env for clear-tamper on the test InfluxDB, with NODE_PUBLIC_KEY_PATH
    at a public key for the node, as the server would have it, and the given keys changed."""
    key = tmp_path / f"{node}.pub"
    key.write_bytes(FakeNode(node_id=node).public_key_pem())
    return influxdb.write_env(tmp_path / ".env", NODE_PUBLIC_KEY_PATH=str(key), **changes)


def position(influxdb, node: str) -> NodePosition:
    """Reads the node's position back from the test InfluxDB."""
    with Store(InfluxSettings.from_env(influxdb.env())) as store:
        return store.position(node)


def test_clear_tamper_records_the_clear(influxdb, node_id, tmp_path):
    """clear-tamper writes a node_tamper_clear point for the node now and
    says so; it needs only the InfluxDB settings, not the broker's."""
    env_file = clear_env(influxdb, tmp_path, node_id)
    before = time.time_ns() // 1_000_000
    result = run_command(env_file, "clear-tamper", node_id, *WHY)
    assert result.returncode == 0, result.stderr
    assert f"cleared tamper on {node_id} at " in result.stdout
    cleared_ms = position(influxdb, node_id).tamper_cleared_ms
    assert cleared_ms is not None
    assert before <= cleared_ms <= time.time_ns() // 1_000_000


def test_clear_tamper_fails_loudly_when_influxdb_is_down(influxdb, node_id, tmp_path):
    """With InfluxDB out of reach, clear-tamper exits 1 and says what it could
    not write, so an operator never thinks a hold was cleared when it was not."""
    env_file = clear_env(influxdb, tmp_path, node_id, INFLUXDB_URL="http://localhost:9")
    result = run_command(env_file, "clear-tamper", node_id, *WHY)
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
    cleared_ms = store.write_tamper_clear(node_id, "checked the mount", "operator")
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
    store.write_tamper_clear(node_id, "checked the mount", "operator")
    cleared = Bench(store, node)
    cleared.handle(signed(node, body(node)))
    assert cleared.nodes.state(node_id, now_ms()) == NodeState.OK


def test_clear_tamper_records_who_ran_it(influxdb, node_id, tmp_path):
    """The clear is tamper evidence, so it keeps the login that ran it, and
    the command says when a running server takes it up."""
    result = run_command(clear_env(influxdb, tmp_path, node_id), "clear-tamper", node_id, *WHY)
    assert result.returncode == 0, result.stderr
    assert f"by {getpass.getuser()} (checked the mount)" in result.stdout
    assert "within 5 s" in result.stdout
    [clear] = stored_points(influxdb, "node_tamper_clear", node_id)
    assert clear["by"] == getpass.getuser()
    assert clear["reason"] == "checked the mount"


def test_clear_tamper_refuses_a_node_with_no_key(influxdb, node_id, tmp_path):
    """A typo such as node-1 for node-01 exits 1 naming the nodes with keys,
    and records nothing, rather than clearing no node and saying it did."""
    typo = node_id + "x"
    result = run_command(clear_env(influxdb, tmp_path, node_id), "clear-tamper", typo, *WHY)
    assert result.returncode == 1
    assert f"{typo} has no key" in result.stderr
    assert node_id in result.stderr
    assert stored_points(influxdb, "node_tamper_clear", typo) == []


def test_a_held_node_reset_with_no_reading_since_is_tamper_with_no_age(store, node_id):
    """A hold, then reset-node, then a restart with no reading since: the node
    is tamper, not stale, and has no age, as no reading since the reset counts."""
    store.write_reading(reading(node_id, seq=1, ts=now_ms() - 10_000, tamper=True))
    store.write_reset(node_id, "flash erased")
    restarted = Bench(store, FakeNode(node_id=node_id))
    restarted.pipeline.start(node_id)
    assert restarted.nodes.state_and_age(node_id, now_ms()) == (NodeState.TAMPER, None)


def test_a_clear_ends_the_hold_on_the_running_server(store, node_id):
    """No restart: the state tick after clear-tamper reads the clear from
    InfluxDB and the re-armed node is ok."""
    node = FakeNode(node_id=node_id)
    running = Bench(store, node)
    # Taken before the clear, so neither can start a new hold after it.
    running.handle(signed(node, body(node, ts=now_ms() - 2_000, tamper=True)))
    running.handle(signed(node, body(node, ts=now_ms() - 1_000)))
    tick = NodeStates(running.nodes, (node_id,), store, clears=store)
    assert tick.tick(now_ms()) == {node_id: NodeState.TAMPER}
    store.write_tamper_clear(node_id, "checked the mount", "operator")
    assert tick.tick(now_ms()) == {node_id: NodeState.OK}
