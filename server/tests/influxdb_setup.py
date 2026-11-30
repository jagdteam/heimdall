"""The test InfluxDB: only the influxdb service from infra/, started once per
run with throwaway passwords, and the server's token made the way
infra/README.md says, plus the helpers the store tests share: a store on it, a
reading to write, and a way to read points straight back. conftest.py loads
this file as a pytest plugin, so its fixtures are there for every test."""

import secrets
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import pytest
from influxdb_client import InfluxDBClient

from heimdall_server.settings import InfluxSettings
from heimdall_server.store import FAR_FUTURE, Reading, Store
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


@pytest.fixture
def store(influxdb: InfluxDB):
    """A store on the test InfluxDB, with the server's token, closed after the test."""
    with Store(InfluxSettings.from_env(influxdb.env())) as opened:
        yield opened


@pytest.fixture
def influx_env(influxdb: InfluxDB, store) -> dict[str, str]:
    """The test InfluxDB's settings for the server. node-01 is reset first, as
    after a flash erase, so the readings other tests stored for it never count
    as its last accepted, and its tamper is cleared, so a tamper another test
    stored for it is not held."""
    store.write_reset("node-01", "a new test")
    store.write_tamper_clear("node-01", "a new test", "tests")
    return influxdb.env()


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


def query(influxdb: InfluxDB, measurement: str, node: str) -> list:
    """Every record of the measurement for the node, read straight from
    InfluxDB and not through the store, oldest first. It reads up to far in
    the future, as the store does, since a reading may be stamped ahead of
    InfluxDB's clock."""
    flux = (
        f'from(bucket: "{influxdb.bucket}") |> range(start: 0, stop: {FAR_FUTURE}) '
        f'|> filter(fn: (r) => r._measurement == "{measurement}" and r.node == "{node}")'
    )
    with InfluxDBClient(url=influxdb.url, token=influxdb.token, org=influxdb.org) as client:
        return [record for table in client.query_api().query(flux) for record in table.records]


def stored_points(influxdb: InfluxDB, measurement: str, node: str) -> list[dict]:
    """Every point of the measurement for the node, one dict per point: its
    time under "_time", its node tag, and each field under its name with the
    type InfluxDB keeps it as."""
    points: dict[datetime, dict] = {}
    for record in query(influxdb, measurement, node):
        point = points.setdefault(record.get_time(), {"_time": record.get_time()})
        point[record.get_field()] = record.get_value()
        point["node"] = record.values["node"]
    return list(points.values())
