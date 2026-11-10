"""Shared test setup: a real broker from infra/ in Docker, and the server run as
a person runs it (python -m heimdall_server), with its output collected.

The broker is the compose project heimdall-server-test on host port 18886,
with certificates and passwords made for this run in a scratch folder, so it
never touches a real broker, .env, or infra/certs. Tests that need it are
skipped, and say so, when Docker is not running.
"""

import os
import queue
import secrets
import shutil
import signal
import ssl
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import paho.mqtt.client as mqtt
import pytest

INFRA_DIR = Path(__file__).resolve().parents[2] / "infra"
BROKER_PORT = 18886


@dataclass(frozen=True)
class Broker:
    """A running test broker: where it is, the CA that signed its certificate,
    and the password of each login."""

    host: str
    port: int
    ca_file: Path
    passwords: dict[str, str]

    def write_server_env(self, path: Path, **changes: str) -> Path:
        """Writes a .env for the server that logs in to this broker as server,
        with the given keys changed, and returns its path."""
        values = {
            "MQTT_HOST": self.host,
            "MQTT_PORT": str(self.port),
            "MQTT_USERNAME": "server",
            "MQTT_PASSWORD": self.passwords["server"],
            "MQTT_CA_FILE": str(self.ca_file),
        }
        values.update(changes)
        path.write_text("".join(f"{key}={value}\n" for key, value in values.items()))
        return path


def docker_is_running() -> bool:
    """True when the docker command exists and its daemon answers."""
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


def accepts_server_login(broker: Broker) -> bool:
    """True when the broker completes a TLS login as server right now."""
    client = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
    client.tls_set(ca_certs=str(broker.ca_file), tls_version=ssl.PROTOCOL_TLS_CLIENT)
    client.username_pw_set("server", broker.passwords["server"])
    try:
        return client.connect(broker.host, broker.port) == mqtt.MQTT_ERR_SUCCESS
    except OSError:
        return False
    finally:
        client.disconnect()


@pytest.fixture(scope="session")
def broker(tmp_path_factory: pytest.TempPathFactory):
    """Starts the test broker once for the whole run and removes it afterwards."""
    if not docker_is_running():
        pytest.skip("needs Docker running: these tests start the broker from infra/")
    root = tmp_path_factory.mktemp("broker")
    certs = root / "certs"
    subprocess.run(
        ["bash", str(INFRA_DIR / "make-certs.sh")],
        env={**os.environ, "BROKER_CERTS_DIR": str(certs)},
        check=True,
        capture_output=True,
    )
    passwords = {"server": secrets.token_hex(16), "node-01": secrets.token_hex(16)}
    env_file = root / "broker.env"
    env_file.write_text(
        f"MQTT_PORT={BROKER_PORT}\n"
        f"BROKER_CERTS_DIR={certs}\n"
        f"MQTT_PASSWORD={passwords['server']}\n"
        f"MQTT_NODE_01_PASSWORD={passwords['node-01']}\n"
    )
    compose = ["docker", "compose", "-p", "heimdall-server-test"]
    compose += ["-f", str(INFRA_DIR / "docker-compose.yml"), "--env-file", str(env_file)]
    subprocess.run([*compose, "up", "-d"], check=True, capture_output=True)
    running = Broker("localhost", BROKER_PORT, certs / "ca.crt", passwords)
    try:
        deadline = time.monotonic() + 30
        while not accepts_server_login(running):
            if time.monotonic() > deadline:
                logs = subprocess.run([*compose, "logs"], capture_output=True, text=True).stdout
                pytest.fail(f"the test broker took no login within 30 s:\n{logs}")
            time.sleep(0.5)
        yield running
    finally:
        subprocess.run([*compose, "down", "-v"], capture_output=True)


class ServerProcess:
    """The server started as python -m heimdall_server --env-file <file>, with
    every line it prints (output and log) collected as it arrives."""

    def __init__(self, env_file: Path) -> None:
        """Starts the server with the given env file. Settings from the test's
        own shell are left out, so a developer's MQTT_* variables cannot leak in."""
        env = {key: value for key, value in os.environ.items() if not key.startswith("MQTT_")}
        self._process = subprocess.Popen(
            [sys.executable, "-u", "-m", "heimdall_server", "--env-file", str(env_file)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )
        self.lines: list[str] = []
        self._arrived: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._read_lines, daemon=True).start()

    def _read_lines(self) -> None:
        """Moves each printed line into the queue until the server's output closes."""
        assert self._process.stdout is not None
        for line in self._process.stdout:
            self._arrived.put(line.rstrip("\n"))

    def wait_for(self, text: str, timeout: float = 10) -> str:
        """Returns the first line containing the text, waiting up to timeout
        seconds, and fails the test with everything printed so far if it never comes."""
        for line in self.lines:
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
