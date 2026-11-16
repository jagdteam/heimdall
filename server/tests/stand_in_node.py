"""Stands in for node-01 before its chip's key exists, so the server side can
be tried end to end with no hardware (server/README.md, Try it without the node).

From server/:  .venv/bin/python -m tests.stand_in_node [--env-file PATH]

It saves a throwaway node public key and a throwaway server private key in a
new temporary folder and prints how to start the server with them. Once you
press Enter, it sends three signed readings 5 s apart, the last one again, and
a copy of the first with its pressure changed, and says what the server
should do with each. The node's private key lives only in memory, so the
saved node key is of no use once this stops.

The server key is a throwaway too, even where the real one exists: it lets a
fresh clone run the server without the real key, it never touches the
committed keys/server.pub, and the real node refuses the acks it signs, so a
stand-in run can never light the real node's green LED.

Its readings are stored as node-01's. Its boot is the time it starts, in
seconds, so each run counts as newer than the last, and newer than the real
node's boots too: record a reset before the real node sends to the same InfluxDB.
"""

import argparse
import base64
import json
import sys
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path

from heimdall_server.__main__ import read_env
from heimdall_server.acks import make_server_key
from heimdall_server.cli import REPO_ROOT
from heimdall_server.settings import PLACEHOLDER_PASSWORD, Settings, SettingsError
from tests.fake_node import FakeNode, base64url

# Seconds between readings, as the real node sends them.
GAP_S = 5
READINGS = 3


def node_password(env: Mapping[str, str]) -> str:
    """Returns node-01's broker password, MQTT_NODE_01_PASSWORD, refusing it
    when it is missing, empty, or still the .env.example placeholder."""
    value = env.get("MQTT_NODE_01_PASSWORD") or ""
    if not value or value == PLACEHOLDER_PASSWORD:
        raise SettingsError("MQTT_NODE_01_PASSWORD is missing or still change-me in .env")
    return value


def write_key(node: FakeNode, folder: Path) -> Path:
    """Saves the node's public key in the folder as node-01.pub, the name the
    server takes the node id from, and returns its path."""
    key_file = folder / f"{node.node_id}.pub"
    key_file.write_bytes(node.public_key_pem())
    return key_file


def write_server_key(folder: Path) -> Path:
    """Makes a throwaway server key in the folder, server.pem readable by its
    owner only and server.pub next to it, and returns the private key's path."""
    private_path = folder / "server.pem"
    make_server_key(private_path, folder / "server.pub")
    return private_path


def tampered(message: str) -> str:
    """The message with 5 hPa added to its pressure and its signature kept, as
    if someone changed it on the way."""
    header, body, signature = message.split(".")
    fields = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    fields["p_hpa"] = round(fields["p_hpa"] + 5, 3)
    changed = json.dumps(fields, separators=(",", ":")).encode("ascii")
    return ".".join([header, base64url(changed), signature])


def messages(
    node: FakeNode, wait: Callable[[float], None] = time.sleep
) -> Iterator[tuple[str, str]]:
    """Yields each message to send, with what the server should do with it.
    Each reading is built only when its turn comes, GAP_S after the last, so
    its time is when it is sent."""
    sent: list[str] = []
    for seq in range(READINGS):
        if seq:
            wait(GAP_S)
        sent.append(node.next_reading())
        yield f"accepted {node.node_id} boot {node.boot} seq {seq} at ...", sent[-1]
    yield "dropped a message from node-01: duplicate (logged at INFO)", sent[-1]
    yield "dropped a message from node-01: bad_signature", tampered(sent[0])


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Reads the command line."""
    parser = argparse.ArgumentParser(
        prog="python -m tests.stand_in_node",
        description="Send signed readings as node-01 with a throwaway key, to try the server.",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=REPO_ROOT / ".env",
        help="the .env file the server reads (default: .env at the repo root)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Saves the key, waits for Enter, then sends every message, and returns
    the exit code: 0 once all are sent, 1 when a setting is refused or the
    broker cannot be reached or refuses one."""
    args = parse_args(argv)
    try:
        env = read_env(args.env_file)
        settings = Settings.from_env(env, args.env_file.resolve().parent)
        password = node_password(env)
    except SettingsError as error:
        print(f"stand-in: {error}", file=sys.stderr)
        return 1
    node = FakeNode(boot=int(time.time()))
    folder = Path(tempfile.mkdtemp(prefix="heimdall-stand-in-"))
    key_file, server_key = write_key(node, folder), write_server_key(folder)
    print(
        "stand-in: in another terminal, from server/, start the server with these keys:\n\n"
        f"  NODE_PUBLIC_KEY_PATH={key_file} SERVER_PRIVATE_KEY_PATH={server_key} "
        ".venv/bin/python -m heimdall_server\n\n"
        'stand-in: press Enter once it logs "subscribed to heimdall/v1/node/+/reading"',
        flush=True,
    )
    try:
        input()
        for expect, message in messages(node):
            node.publish(
                settings.mqtt_host, settings.mqtt_port, settings.ca_file, password, message
            )
            print(f"stand-in: sent; the server should print: {expect}", flush=True)
    except KeyboardInterrupt:
        print("stand-in: stopped", file=sys.stderr)
        return 1
    except (OSError, RuntimeError) as error:
        print(f"stand-in: cannot send to {settings.mqtt_host}: {error}", file=sys.stderr)
        return 1
    print("stand-in: done; stop the server with Ctrl-C", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
