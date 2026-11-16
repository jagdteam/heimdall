"""Shared test setup: a real broker from infra/ in Docker, and the server run as
a person runs it (python -m heimdall_server), with its output collected.

The shared broker is the compose project heimdall-server-test on host port
18886; a test that stops its broker or changes its certificate gets one of
its own on 18887. Certificates and passwords are made for each in a scratch
folder, so they never touch a real broker, .env, or infra/certs. Tests that need it are
skipped, and say so, when Docker is not running.
"""

import os
import queue
import re
import secrets
import shutil
import signal
import ssl
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import paho.mqtt.client as mqtt
import pytest

from heimdall_server.acks import make_server_key
from tests.fake_node import FakeNode

# The test InfluxDB and the checks' test setup live in their own files, to keep this one short.
pytest_plugins = ["tests.influxdb_setup", "tests.check_helpers"]

INFRA_DIR = Path(__file__).resolve().parents[2] / "infra"
COMPOSE_FILE = INFRA_DIR / "docker-compose.yml"
BROKER_PORT = 18886


def make_certs(folder: Path, *extra_hosts: str) -> Path:
    """Runs a copy of infra/make-certs.sh in the given folder, which then holds
    a certs/ folder of its own, and returns that certs folder. infra/certs is
    never touched. Run again in the same folder, it keeps the CA."""
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(INFRA_DIR / "make-certs.sh", folder)
    subprocess.run(
        ["bash", str(folder / "make-certs.sh"), *extra_hosts], check=True, capture_output=True
    )
    return folder / "certs"


def compose_environment() -> dict[str, str]:
    """This shell's environment without the variables docker-compose.yml fills
    in, such as MQTT_PORT. Compose lets a shell variable override the same key
    in --env-file, so a developer's exported .env must never reach a test broker."""
    used = set(re.findall(r"\$\{([A-Z0-9_]+)", COMPOSE_FILE.read_text()))
    return {key: value for key, value in os.environ.items() if key not in used}


@dataclass(frozen=True)
class Broker:
    """A running test broker: where it is, the CA that signed its certificate,
    the password of each login, and the compose project that runs it."""

    host: str
    port: int
    ca_file: Path
    passwords: dict[str, str]
    project: str
    root: Path

    def write_server_env(self, path: Path, node: FakeNode, **changes: str) -> Path:
        """Writes a .env for the server that logs in to this broker, checks
        readings against the fake node's public key, written next to it as
        node-01.pub, and signs acks with a throwaway server key made next to it
        (server.pem, and server.pub to check acks with), with the given keys
        changed, and returns its path."""
        key_file = path.parent / f"{node.node_id}.pub"
        key_file.write_bytes(node.public_key_pem())
        server_key = path.parent / "server.pem"
        if not server_key.exists():
            make_server_key(server_key, path.parent / "server.pub")
        values = {
            "MQTT_HOST": self.host,
            "MQTT_PORT": str(self.port),
            "MQTT_PASSWORD": self.passwords["server"],
            "MQTT_CA_FILE": str(self.ca_file),
            "NODE_PUBLIC_KEY_PATH": str(key_file),
            "SERVER_PRIVATE_KEY_PATH": str(server_key),
        }
        values.update(changes)
        path.write_text("".join(f"{key}={value}\n" for key, value in values.items()))
        return path

    def compose(self, *args: str, certs: Path | None = None) -> None:
        """Runs docker compose for this broker, with its certificates mounted
        from the given folder (its own by default) in place of infra/certs."""
        certs = certs or self.ca_file.parent
        override = self.root / f"certs-{certs.parent.name}.yml"
        override.write_text(f'services:\n  mosquitto:\n    volumes:\n      - "{certs}:/certs:ro"\n')
        command = ["docker", "compose", "-p", self.project, "-f", str(COMPOSE_FILE)]
        command += ["-f", str(override), "--env-file", str(self.root / "broker.env"), *args]
        result = subprocess.run(command, env=compose_environment(), capture_output=True, text=True)
        if result.returncode != 0:
            pytest.fail(f"docker compose {' '.join(args)} failed:\n{result.stderr}")

    def wait_until_ready(self) -> None:
        """Waits up to 30 s for the broker to take a login over TLS."""
        deadline = time.monotonic() + 30
        while not accepts_a_login(self):
            if time.monotonic() > deadline:
                pytest.fail("the test broker took no login within 30 s")
            time.sleep(0.5)


def docker_is_running() -> bool:
    """True when the docker command exists and its daemon answers."""
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


def accepts_a_login(broker: Broker) -> bool:
    """True when the broker completes a TLS login right now. It logs in as
    tello-01, which no server test uses: the broker names each session after
    its login, so a check as server would share the running server's session,
    push it off, and, starting clean, throw away the readings queued for it."""
    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.tls_set(ca_certs=str(broker.ca_file), tls_version=ssl.PROTOCOL_TLS_CLIENT)
    client.username_pw_set("tello-01", broker.passwords["tello-01"])
    try:
        return client.connect(broker.host, broker.port) == mqtt.MQTT_ERR_SUCCESS
    except OSError:
        return False
    finally:
        client.disconnect()


@contextmanager
def running_broker(root: Path, project: str, port: int):
    """Starts a test broker as the given compose project on the given host
    port, with certificates and passwords made in root, and removes it,
    with its saved messages, on the way out."""
    if not docker_is_running():
        pytest.skip("needs Docker running: these tests start the broker from infra/")
    certs = make_certs(root / "make-certs")
    passwords = {login: secrets.token_hex(16) for login in ("server", "node-01", "tello-01")}
    (root / "broker.env").write_text(
        f"MQTT_PORT={port}\n"
        f"MQTT_PASSWORD={passwords['server']}\n"
        f"MQTT_NODE_01_PASSWORD={passwords['node-01']}\n"
        f"MQTT_TELLO_01_PASSWORD={passwords['tello-01']}\n"
    )
    broker = Broker("localhost", port, certs / "ca.crt", passwords, project, root)
    try:
        # Only the broker: the server's tests need nothing else from infra/.
        broker.compose("up", "-d", "mosquitto")
        broker.wait_until_ready()
        yield broker
    finally:
        broker.compose("down", "-v")


@pytest.fixture(scope="session")
def broker(tmp_path_factory: pytest.TempPathFactory):
    """The test broker shared by the whole run, for tests that leave it as they found it."""
    root = tmp_path_factory.mktemp("broker")
    with running_broker(root, "heimdall-server-test", BROKER_PORT) as shared:
        yield shared


@pytest.fixture
def own_broker(tmp_path: Path):
    """A broker for one test alone, for tests that stop it or change its
    certificate. Host port 18887, next to the shared broker's."""
    with running_broker(tmp_path, "heimdall-server-test-own", BROKER_PORT + 1) as own:
        yield own


class ServerProcess:
    """The server started as python -m heimdall_server --env-file <file>, with
    every line it prints (output and log) collected as it arrives."""

    def __init__(self, env_file: Path, *options: str, output_closed: bool = False) -> None:
        """Starts the server with the given env file and any other options.
        Settings from the test's own shell are left out, so a developer's
        MQTT_* variables cannot leak in. With output_closed, its standard
        output is closed from the start, as when it runs into | head -1 after
        the first line, and only its log is collected."""
        env = {key: value for key, value in os.environ.items() if not key.startswith("MQTT_")}
        command = [sys.executable, "-u", "-m", "heimdall_server", "--env-file", str(env_file)]
        self._process = subprocess.Popen(
            [*command, *options],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if output_closed else subprocess.STDOUT,
            text=True,
            env=env,
        )
        self._collected = self._process.stdout
        if output_closed:
            assert self._process.stdout is not None
            self._process.stdout.close()
            self._collected = self._process.stderr
        self.lines: list[str] = []
        self._arrived: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._read_lines, daemon=True).start()

    def _read_lines(self) -> None:
        """Moves each collected line into the queue until the server's output closes."""
        assert self._collected is not None
        for line in self._collected:
            self._arrived.put(line.rstrip("\n"))

    def wait_for(self, text: str, timeout: float = 10, since: int = 0) -> str:
        """Returns the first line containing the text, from line number since
        on, waiting up to timeout seconds, and fails the test with everything
        printed so far if it never comes. Pass len(lines) as since to wait for
        a line that has not been printed yet."""
        for line in self.lines[since:]:
            if text in line:
                return line
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                line = self._arrived.get(timeout=remaining)
            except queue.Empty:
                break
            self.lines.append(line)
            if text in line:
                return line
        printed = "\n".join(self.lines)
        pytest.fail(f"server never printed {text!r} in {timeout} s; it printed:\n{printed}")

    def wait_for_exit(self, timeout: float = 15) -> int:
        """Waits for the server to stop by itself and returns its exit code."""
        code = self._process.wait(timeout=timeout)
        time.sleep(0.2)  # lets the reader thread take the last lines
        while not self._arrived.empty():
            self.lines.append(self._arrived.get())
        return code

    def stop(self) -> int:
        """Asks the server to stop as docker or a terminal would (SIGTERM) and
        returns its exit code."""
        if self._process.poll() is None:
            self._process.send_signal(signal.SIGTERM)
        return self.wait_for_exit()
