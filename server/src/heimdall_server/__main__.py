"""Runs the server: python -m heimdall_server [--env-file PATH]

Step 3 prints every reading it receives, one line each: the topic, a space,
then the message as received. Log lines go to stderr and start with "server:".
"""

import argparse
import logging
import os
import signal
import ssl
import sys
from pathlib import Path

from dotenv import dotenv_values

from heimdall_server.settings import Settings, SettingsError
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

log = logging.getLogger("heimdall_server")


def print_reading(topic: str, payload: bytes) -> None:
    """Prints one reading as "topic message", both made safe for a terminal."""
    print(f"{printable(topic.encode())} {printable(payload)}", flush=True)


def load_settings(env_file: Path) -> Settings:
    """Reads the settings from the env file. A variable already set in the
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
    settings = Settings.from_env(values, env_file.resolve().parent)
    if not settings.ca_file.is_file():
        raise SettingsError(
            f"no CA certificate at {settings.ca_file}; use ca.crt from infra/certs on the "
            "broker's machine (infra/README.md)"
        )
    return settings


def main(argv: list[str] | None = None) -> int:
    """Runs until Ctrl-C or SIGTERM and returns the exit code: 0 after a clean
    stop, 1 when the settings, the broker's certificate, or the login is
    refused, another server takes over, or handling a reading fails."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_server",
        description="Receive the heimdall node's readings from the MQTT broker and print them.",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=REPO_ROOT / ".env",
        help="the .env file to read settings from (default: .env at the repo root)",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="server: %(levelname)s %(message)s", stream=sys.stderr
    )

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
