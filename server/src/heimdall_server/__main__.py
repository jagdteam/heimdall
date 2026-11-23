"""Runs the server, or one of its operator commands:

python -m heimdall_server [--env-file PATH] [--replay-flight LOG [--replay-from S] [--replay-to S]]
    Checks every reading it receives (docs/data-schema.md, Server checks) and
    stores the outcome in InfluxDB before confirming it to the broker: an
    accepted reading is written, prints as one line starting "accepted", and
    is acked to its node with the node's state, and a dropped one is written
    as a node_reject and logged with its reason. Every 5 s it stores each
    node's state as node_state. It also stores the drone's states and altitude:
    live and signed with DRONE_PUBLIC_KEY_PATH set, or replayed at real speed
    from a Gjallarhorn flight log with --replay-flight (server/README.md).
python -m heimdall_server [--env-file PATH] reset-node NODE --reason TEXT
    Records that NODE's flash was erased, before it comes back (server/README.md).
python -m heimdall_server [--env-file PATH] gap-report [--node NODE] --start TIME --end TIME
        [--csv PATH]
    Reports the readings a node sent in a time range against those expected,
    its uptime, and every gap with the evidence for its cause (server/README.md).
python -m heimdall_server [--env-file PATH] make-server-key
    Makes the server's signing key, once, on the machine the server runs on (server/README.md).

Log lines go to stderr and start with "server:".
"""

import argparse
import logging
import os
import signal
import ssl
import sys
import threading
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from dotenv import dotenv_values

from heimdall_server.acks import (
    AckSigner,
    load_server_key,
    make_server_key,
    missing_key_help,
    server_public_path,
)
from heimdall_server.checks import NodeKeys, ReadingChecker
from heimdall_server.cli import parse_args
from heimdall_server.gap_output import format_report, write_csv
from heimdall_server.gap_reader import read_report, to_ms
from heimdall_server.handling import AckedReadings, NodeStates
from heimdall_server.live_drone import LiveDronePlan, RunningLiveDrone
from heimdall_server.nodes import Nodes
from heimdall_server.pipeline import ReadingPipeline
from heimdall_server.replay import ReplayPlan
from heimdall_server.settings import InfluxSettings, Settings, SettingsError, server_key_path
from heimdall_server.store import Store, StoreError
from heimdall_server.subscriber import (
    AnotherServerError,
    BrokerUnreachableError,
    LoginRefusedError,
    ReadingHandlerError,
    ReadingSubscriber,
)

log = logging.getLogger("heimdall_server")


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
    """Reads the broker settings from the env file and checks that the CA file,
    the node's public key file, and the server's private key file are there."""
    settings = Settings.from_env(read_env(env_file), env_file.resolve().parent)
    if not settings.ca_file.is_file():
        raise SettingsError(
            f"no CA certificate at {settings.ca_file}; use ca.crt from infra/certs on the "
            "broker's machine (infra/README.md)"
        )
    if not settings.node_key_file.is_file():
        raise SettingsError(
            f"NODE_PUBLIC_KEY_PATH: no node public key at {settings.node_key_file}; the node's "
            "key is exported from its chip in step 4 as keys/node-01.pub; to try the server "
            "before then, run the stand-in node, python -m tests.stand_in_node (server/README.md)"
        )
    if not settings.server_key_file.is_file():
        raise SettingsError(
            f"SERVER_PRIVATE_KEY_PATH: no server private key at {settings.server_key_file}; "
            + missing_key_help(server_public_path(env_file))
        )
    return settings


def load_node_keys(settings: Settings) -> NodeKeys:
    """Loads the node's public key from NODE_PUBLIC_KEY_PATH, raising
    SettingsError naming that key when the file is not a node's P-256 public key."""
    try:
        return NodeKeys.from_file(settings.node_key_file)
    except ValueError as error:
        raise SettingsError(f"NODE_PUBLIC_KEY_PATH: {error}") from error


def load_signer(settings: Settings) -> AckSigner:
    """Loads the server's private key from SERVER_PRIVATE_KEY_PATH, raising
    SettingsError naming that key when the file is not a P-256 private key."""
    try:
        return AckSigner(load_server_key(settings.server_key_file))
    except ValueError as error:
        raise SettingsError(f"SERVER_PRIVATE_KEY_PATH: {error}") from error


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


def gap_report(env_file: Path, args: argparse.Namespace) -> int:
    """Prints the gap report for the node over the range the arguments give,
    and with --csv writes its gaps there. Returns 0, or 1 when the settings are
    refused, InfluxDB cannot be read, or the file cannot be written. Needs only
    the InfluxDB settings."""
    try:
        settings = InfluxSettings.from_env(read_env(env_file))
        report = read_report(settings, args.node, to_ms(args.start), to_ms(args.end))
        print(format_report(report), flush=True)
        if args.csv is not None:
            write_csv(report, args.csv)
    except (SettingsError, StoreError, OSError) as error:
        log.error("%s", error)
        return 1
    return 0


def make_key(env_file: Path) -> int:
    """Makes the server's key: the private key at SERVER_PRIVATE_KEY_PATH,
    readable by this user only, and the public key as keys/server.pub next to
    the env file, to commit. Returns 0, or 1 when the setting is refused or
    either file is already there; an existing key is never replaced."""
    try:
        private_path = server_key_path(read_env(env_file), env_file.resolve().parent)
    except SettingsError as error:
        log.error("%s", error)
        return 1
    public_path = server_public_path(env_file)
    try:
        make_server_key(private_path, public_path)
    except FileExistsError as error:
        refused = str(error)
        if not private_path.exists():
            refused = f"no server private key at {private_path}; {missing_key_help(public_path)}"
        log.error("%s", refused)
        return 1
    print(f"private key: {private_path} (keep it on this machine; never commit it)")
    print(f"public key: {public_path} (commit it; the node firmware needs it)")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Runs the command, or the server until Ctrl-C or SIGTERM, and returns the
    exit code (see run_server for the server's)."""
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, format="server: %(levelname)s %(message)s", stream=sys.stderr
    )
    if args.command == "reset-node":
        return reset_node(args.env_file, args.node, args.reason)
    if args.command == "gap-report":
        return gap_report(args.env_file, args)
    if args.command == "make-server-key":
        return make_key(args.env_file)
    return run_server(args)


def load_drone(args: argparse.Namespace) -> ReplayPlan | LiveDronePlan | None:
    """The flight to replay, else the live feed if DRONE_PUBLIC_KEY_PATH is set,
    else None. Raises SettingsError for a broken log or a refused setting."""
    env = read_env(args.env_file)
    if args.replay_flight is None:
        return LiveDronePlan.load(env, args.env_file.resolve().parent)
    return ReplayPlan.load(env, args.replay_flight, args.replay_from, args.replay_to)


def run_server(args: argparse.Namespace) -> int:
    """Runs the server, and the flight replay if asked, until Ctrl-C or SIGTERM.
    Returns 0 after a clean stop, or 1 when the settings, a key, the broker's
    certificate, or the login is refused, another server takes over, handling
    a reading fails, or the replay fails."""
    try:
        settings = load_settings(args.env_file)
        keys = load_node_keys(settings)
        signer = load_signer(settings)
        influx = InfluxSettings.from_env(read_env(args.env_file))
        plan = load_drone(args)
    except SettingsError as error:
        log.error("%s", error)
        return 1
    # The 5 s state tick has its own connection, so it never waits on a reading's write.
    with Store(influx) as store, Store(influx) as state_store:
        return serve(settings, keys, signer, store, state_store, plan)


def serve(
    settings: Settings,
    keys: NodeKeys,
    signer: AckSigner,
    store: Store,
    state_store: Store,
    plan: ReplayPlan | LiveDronePlan | None,
) -> int:
    """Runs the server until Ctrl-C or SIGTERM: checks readings against keys, stores them
    in store, acks them with signer, stores each node's state every 5 s in state_store,
    follows the drone as plan says, and returns the exit code run_server describes."""
    log.info("checking readings from %s", ", ".join(keys.nodes))
    nodes = Nodes()
    # Set once the server starts to stop: it ends the subscriber's worker, any
    # wait for InfluxDB in the pipeline, and the 5 s state tick together.
    stopping = threading.Event()
    pipeline = ReadingPipeline(store, ReadingChecker(keys, nodes), nodes, stopping)
    # The drone's altitude is corrected with the node's pressure as the server has it; one node.
    drone = plan and plan.open(partial(nodes.reference, keys.nodes[0]))
    live = drone.receive if isinstance(drone, RunningLiveDrone) else None
    acked = AckedReadings(pipeline, nodes, signer)
    try:
        subscriber = ReadingSubscriber(settings, acked, stopping, live)
    except ssl.SSLError as error:
        log.error("MQTT_CA_FILE %s is not a CA certificate: %s", settings.ca_file, error)
        return 1
    states = NodeStates(nodes, keys.nodes, state_store)
    threading.Thread(target=states.run, args=(stopping,), name="states", daemon=True).start()
    if drone:
        drone.start(subscriber.request_stop)
    try:
        code = listen(settings, subscriber)
    finally:
        stopping.set()
        error = drone.finish() if drone else None
    if error is not None:
        log.error("the %s stopped: %s", "live drone feed" if live else "flight replay", error)
        return 1
    if code == 0:
        log.info("stopped")
    return code


def listen(settings: Settings, subscriber: ReadingSubscriber) -> int:
    """Runs the subscriber until Ctrl-C or SIGTERM, and returns the exit code
    run_server describes, logging why when it is 1."""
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
