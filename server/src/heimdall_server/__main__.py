"""Runs the server, or one of its operator commands:

python -m heimdall_server [--env-file PATH]
    Step 3 prints every reading it receives, one line each: the topic, a
    space, then the message as received.
python -m heimdall_server [--env-file PATH] reset-node NODE --reason TEXT
    Records that NODE's flash was erased, before it comes back (server/README.md).

Log lines go to stderr and start with "server:".
"""

import argparse
import logging
import os
import re
import signal
import ssl
import sys
from datetime import UTC, datetime
from pathlib import Path

from dotenv import dotenv_values

from heimdall_server.settings import InfluxSettings, Settings, SettingsError
from heimdall_server.store import Store, StoreError
from heimdall_server.subscriber import (
    AnotherServerError,
    BrokerUnreachableError,
    LoginRefusedError,
    ReadingHandlerError,
    ReadingSubscriber,
    printable,
)

# This file is server/src/heimdall_server/__main__.py, so the repo root is three folders up.
REPO_ROOT = Path(__file__).resolve().parents[3]

# A node id as docs/data-schema.md (Conventions) allows it.
NODE_ID = re.compile(r"[a-z0-9-]{1,32}")

log = logging.getLogger("heimdall_server")


def print_reading(topic: str, payload: bytes) -> None:
    """Prints one reading as "topic message", both made safe for a terminal."""
    print(f"{printable(topic.encode())} {printable(payload)}", flush=True)


def read_env(env_file: Path) -> dict[str, str]:
    """Reads every value from the env file. A variable already set in the
    shell wins over the file, as usual for .env files. Values are read as
    written, with no ${...} filled in, so a $ in a password is seen and refused."""
    if not env_file.is_file():
        raise SettingsError(f"no env file at {env_file}; copy .env.example to .env (README.md)")
    values = {
        key: value
        for key, value in dotenv_values(env_file, interpolate=False).items()
        if value is not None
    }
    values.update(os.environ)
    return values


def load_settings(env_file: Path) -> Settings:
    """Reads the broker settings from the env file and checks the CA file is there."""
    settings = Settings.from_env(read_env(env_file), env_file.resolve().parent)
    if not settings.ca_file.is_file():
        raise SettingsError(
            f"no CA certificate at {settings.ca_file}; use ca.crt from infra/certs on the "
            "broker's machine (infra/README.md)"
        )
    return settings


def node_id(text: str) -> str:
    """Checks a node id given on the command line, for argparse."""
    if not NODE_ID.fullmatch(text):
        raise argparse.ArgumentTypeError(f"a node id is 1 to 32 of a-z, 0-9, and -, not {text!r}")
    return text


def reason(text: str) -> str:
    """Checks the reason given for a reset, for argparse: one line of printable
    text that says something, so it reads back as written and sends no control
    codes to whoever prints it."""
    if not text.isprintable():
        raise argparse.ArgumentTypeError("the reason must be one line of printable text")
    if not text.strip():
        raise argparse.ArgumentTypeError("the reason must not be empty")
    return text.strip()


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Reads the command line. With no command, the server runs; argparse
    exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_server",
        usage="%(prog)s [-h] [--env-file ENV_FILE] [COMMAND ...]",
        description="Receive the heimdall node's readings from the MQTT broker and print them.",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=REPO_ROOT / ".env",
        help="the .env file to read settings from (default: .env at the repo root)",
    )
    commands = parser.add_subparsers(
        dest="command",
        title="commands",
        description="With no command, the server runs.",
        metavar="COMMAND",
    )
    reset = commands.add_parser(
        "reset-node",
        help="record that a node's flash was erased, before it comes back (server/README.md)",
    )
    reset.add_argument("node", type=node_id, metavar="NODE", help="the node id, such as node-01")
    reset.add_argument("--reason", type=reason, required=True, help="why, such as 'flash erased'")
    return parser.parse_args(argv)


def reset_node(env_file: Path, node: str, why: str) -> int:
    """Writes a node_reset point for the node now, with the reason, and returns
    the exit code: 0 once InfluxDB has it, 1 when the settings are refused or
    InfluxDB cannot take it. Needs only the InfluxDB settings."""
    try:
        settings = InfluxSettings.from_env(read_env(env_file))
    except SettingsError as error:
        log.error("%s", error)
        return 1
    with Store(settings) as store:
        try:
            at = store.write_reset(node, why)
        except StoreError as error:
            log.error("%s", error)
            return 1
    when = datetime.fromtimestamp(at / 1000, UTC).isoformat(timespec="milliseconds")
    print(f"reset {node} at {when} ({why})", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    """Runs the command, or the server until Ctrl-C or SIGTERM, and returns the
    exit code. The server returns 0 after a clean stop, and 1 when the
    settings, the broker's certificate, or the login is refused, another
    server takes over, or handling a reading fails."""
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="server: %(levelname)s %(message)s", stream=sys.stderr
    )
    if args.command == "reset-node":
        return reset_node(args.env_file, args.node, args.reason)

    try:
        settings = load_settings(args.env_file)
    except SettingsError as error:
        log.error("%s", error)
        return 1
    try:
        subscriber = ReadingSubscriber(settings, print_reading)
    except ssl.SSLError as error:
        log.error("MQTT_CA_FILE %s is not a CA certificate: %s", settings.ca_file, error)
        return 1

    # Ctrl-C and docker stop end the server cleanly, between messages. The
    # handlers only set a flag; run() does the disconnecting.
    signal.signal(signal.SIGTERM, lambda signum, frame: subscriber.request_stop())
    signal.signal(signal.SIGINT, lambda signum, frame: subscriber.request_stop())

    try:
        subscriber.run()
    except ssl.SSLCertVerificationError as error:
        log.error(
            "cannot verify the broker's certificate against %s: %s",
            settings.ca_file,
            error.verify_message,
        )
        return 1
    except (LoginRefusedError, BrokerUnreachableError, AnotherServerError) as error:
        log.error("%s", error)
        return 1
    except ReadingHandlerError as error:
        log.error("%s", error)
        # Standard output may be a closed pipe, as with | head -1; pointing it
        # at /dev/null stops Python printing a second error when it exits.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 1
    log.info("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
