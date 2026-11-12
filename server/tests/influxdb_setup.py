"""The test InfluxDB: only the influxdb service from infra/, started once per
run with throwaway passwords, and the server's token made the way
infra/README.md says. conftest.py loads this file as a pytest plugin, so its
fixtures are there for every test."""

import secrets
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from tests.conftest import COMPOSE_FILE, compose_environment, docker_is_running

# The test InfluxDB's host port, apart from the real 8086 and the stack tests' 18086.
INFLUXDB_PORT = 18088


@dataclass(frozen=True)
class InfluxDB:
    """A running test InfluxDB from infra/: where it is, its org and bucket, and
    the server's token, made by infra/influxdb/server-token.sh as infra/README.md
    says. The token is left out of repr, so a failing test never prints it."""

    url: str
    token: str = field(repr=False)
    org: str
    bucket: str

    def env(self, **changes: str) -> dict[str, str]:
        """The server's InfluxDB settings for this InfluxDB, with the given keys changed."""
        values = {
            "INFLUXDB_URL": self.url,
            "INFLUXDB_TOKEN": self.token,
            "INFLUXDB_ORG": self.org,
            "INFLUXDB_BUCKET": self.bucket,
        }
        values.update(changes)
        return values

    def write_env(self, path: Path, **changes: str) -> Path:
        """Writes a .env with this InfluxDB's settings, with the given keys changed,
        and returns its path."""
        path.write_text("".join(f"{key}={value}\n" for key, value in self.env(**changes).items()))
        return path


@pytest.fixture(scope="session")
def influxdb(tmp_path_factory: pytest.TempPathFactory):
    """A test InfluxDB shared by the whole run: only the influxdb service from
    infra/, as the compose project heimdall-server-test-influxdb on host port
    18088, with throwaway passwords. Removed, with its data, on the way out.
    Tests keep apart by each using node ids of their own."""
    if not docker_is_running():
        pytest.skip("needs Docker running: these tests start InfluxDB from infra/")
    root = tmp_path_factory.mktemp("influxdb")
    env_file = root / "influxdb.env"
    # Compose checks the broker's required passwords even when it starts only
    # InfluxDB, so they get throwaway values too; the broker never starts.
    env_file.write_text(
        f"INFLUXDB_PORT={INFLUXDB_PORT}\n"
        f"INFLUXDB_ADMIN_PASSWORD={secrets.token_hex(16)}\n"
        f"GRAFANA_INFLUXDB_PASSWORD={secrets.token_hex(16)}\n"
        f"MQTT_PASSWORD={secrets.token_hex(16)}\n"
        f"MQTT_NODE_01_PASSWORD={secrets.token_hex(16)}\n"
    )
    command = ["docker", "compose", "-p", "heimdall-server-test-influxdb"]
    command += ["-f", str(COMPOSE_FILE), "--env-file", str(env_file)]

    def compose(*args: str) -> str:
        """Runs docker compose for the test InfluxDB and returns its output."""
        result = subprocess.run(
            [*command, *args],
            env=compose_environment(),
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
        )
        if result.returncode != 0:
            pytest.fail(f"docker compose {' '.join(args[:2])} failed:\n{result.stderr}")
        return result.stdout

    try:
        compose("up", "-d", "--wait", "influxdb")
        token = compose("exec", "-T", "influxdb", "sh", "/server-token.sh").strip()
        yield InfluxDB(f"http://localhost:{INFLUXDB_PORT}", token, "heimdall", "heimdall")
    finally:
        compose("down", "-v")


@pytest.fixture
def node_id() -> str:
    """A node id no other test uses, so tests sharing the InfluxDB never see each other's points."""
    return f"node-{secrets.token_hex(4)}"
