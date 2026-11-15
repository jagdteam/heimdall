"""Tests for the operator's reset-node command, run as server/README.md says
(python -m heimdall_server reset-node NODE --reason TEXT), against the test
InfluxDB: it records the reset, refuses a bad node id or an empty reason
without writing anything, and fails loudly when InfluxDB cannot be reached."""

import os
import subprocess
import sys
import time

from heimdall_server.settings import InfluxSettings
from heimdall_server.store import NodePosition, Store


def run_command(env_file, *args: str) -> subprocess.CompletedProcess:
    """Runs python -m heimdall_server --env-file env_file with the given
    arguments, as an operator would, with nothing from the test's own shell's
    INFLUXDB_* or MQTT_* variables, and returns its exit code and output."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("INFLUXDB_", "MQTT_"))
    }
    return subprocess.run(
        [sys.executable, "-m", "heimdall_server", "--env-file", str(env_file), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )


def position(influxdb, node: str) -> NodePosition:
    """Reads the node's position back from the test InfluxDB."""
    with Store(InfluxSettings.from_env(influxdb.env())) as store:
        return store.position(node)


def test_reset_node_records_the_reset(influxdb, node_id, tmp_path):
    """reset-node writes a node_reset point for the node now and says so; it
    needs only the InfluxDB settings, not the broker's."""
    env_file = influxdb.write_env(tmp_path / ".env")
    before = time.time_ns() // 1_000_000
    result = run_command(env_file, "reset-node", node_id, "--reason", "flash erased")
    assert result.returncode == 0, result.stderr
    assert f"reset {node_id} at " in result.stdout
    reset_ms = position(influxdb, node_id).reset_ms
    assert reset_ms is not None
    assert before <= reset_ms <= time.time_ns() // 1_000_000


def test_reset_node_refuses_a_bad_node_id(influxdb, tmp_path):
    """A node id outside the schema's [a-z0-9-]{1,32} is refused, by name,
    before anything is written."""
    env_file = influxdb.write_env(tmp_path / ".env")
    for bad in ["Node-01", "node_01", "x" * 33, ""]:
        result = run_command(env_file, "reset-node", bad, "--reason", "flash erased")
        assert result.returncode == 2, bad
        assert "node id" in result.stderr
        assert position(influxdb, bad).reset_ms is None


def test_reset_node_needs_a_reason(influxdb, node_id, tmp_path):
    """A reset without a reason, with an empty one, or with one that is not a
    single line of printable text is refused and writes nothing."""
    env_file = influxdb.write_env(tmp_path / ".env")
    assert run_command(env_file, "reset-node", node_id).returncode == 2
    for bad in ["  ", "flash\nerased", "flash\x1b[2Jerased"]:
        result = run_command(env_file, "reset-node", node_id, "--reason", bad)
        assert result.returncode == 2, repr(bad)
        assert "reason" in result.stderr
    assert position(influxdb, node_id).reset_ms is None


def test_reset_node_fails_loudly_when_influxdb_is_down(influxdb, node_id, tmp_path):
    """With InfluxDB out of reach, reset-node exits 1 and says what it could not
    write and where, so an operator never thinks a reset was recorded when it was not."""
    env_file = influxdb.write_env(tmp_path / ".env", INFLUXDB_URL="http://localhost:9")
    result = run_command(env_file, "reset-node", node_id, "--reason", "flash erased")
    assert result.returncode == 1
    assert (
        f"could not write node_reset {node_id} to InfluxDB at http://localhost:9" in result.stderr
    )
    assert influxdb.token not in result.stderr


def test_reset_node_refuses_missing_influxdb_settings(influxdb, node_id, tmp_path):
    """An env file without INFLUXDB_TOKEN is refused by name, with exit 1."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"INFLUXDB_URL={influxdb.url}\nINFLUXDB_ORG=heimdall\nINFLUXDB_BUCKET=heimdall\n"
    )
    result = run_command(env_file, "reset-node", node_id, "--reason", "flash erased")
    assert result.returncode == 1
    assert "INFLUXDB_TOKEN" in result.stderr
