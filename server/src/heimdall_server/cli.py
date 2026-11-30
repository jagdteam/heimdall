"""The server's command line: the options and commands python -m heimdall_server
takes, as __main__.py describes them, each checked as argparse reads it."""

import argparse
from datetime import UTC, datetime
from pathlib import Path

from heimdall_server.store import NODE_ID

# This file is server/src/heimdall_server/cli.py, so the repo root is three folders up.
REPO_ROOT = Path(__file__).resolve().parents[3]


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


def utc_time(text: str) -> datetime:
    """Checks an ISO 8601 time given on the command line, for argparse, and
    returns it in UTC. A time with no offset is taken as UTC already."""
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"a time as ISO 8601 in UTC, such as 2026-11-20T18:00:00Z, not {text!r}"
        ) from None
    return when.replace(tzinfo=UTC) if when.tzinfo is None else when.astimezone(UTC)


def add_record_command(commands, name: str, summary: str, example: str) -> None:
    """Adds an operator record command, NAME NODE --reason TEXT, with summary
    as its help and example as the reason its help shows."""
    command = commands.add_parser(name, help=f"{summary} (server/README.md)")
    command.add_argument("node", type=node_id, metavar="NODE", help="the node id, such as node-01")
    command.add_argument("--reason", type=reason, required=True, help=f"why, such as '{example}'")


def add_gap_report(commands) -> None:
    """Adds the gap-report command and its options."""
    gap_report = commands.add_parser(
        "gap-report",
        help="report a node's readings, uptime, and gaps in a time range (server/README.md)",
    )
    gap_report.add_argument(
        "--node", type=node_id, default="node-01", help="the node (default: node-01)"
    )
    gap_report.add_argument(
        "--start", type=utc_time, required=True, help="the range's start, ISO 8601 UTC"
    )
    gap_report.add_argument(
        "--end", type=utc_time, required=True, help="the range's end, ISO 8601 UTC"
    )
    gap_report.add_argument(
        "--csv", type=Path, metavar="PATH", help="also write one row per gap here"
    )


def add_replay_options(parser: argparse.ArgumentParser) -> None:
    """Adds the options that replay a flight log alongside the server."""
    parser.add_argument(
        "--replay-flight",
        type=Path,
        metavar="LOG",
        help="also replay this Gjallarhorn flight log as the drone, at real speed",
    )
    parser.add_argument(
        "--replay-from", type=float, metavar="S", help="replay from S seconds into the log"
    )
    parser.add_argument("--replay-to", type=float, metavar="S", help="replay up to S seconds in")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Reads the command line. With no command, the server runs; argparse
    exits 2 with a message on anything it refuses."""
    parser = argparse.ArgumentParser(
        prog="python -m heimdall_server",
        usage="%(prog)s [-h] [--env-file ENV_FILE] [COMMAND ...]",
        description=(
            "Receive the heimdall node's readings from the MQTT broker, check them, "
            "store them in InfluxDB, and print each accepted one."
        ),
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=REPO_ROOT / ".env",
        help="the .env file to read settings from (default: .env at the repo root)",
    )
    add_replay_options(parser)
    commands = parser.add_subparsers(
        dest="command",
        title="commands",
        description="With no command, the server runs.",
        metavar="COMMAND",
    )
    add_record_command(
        commands,
        "reset-node",
        "record that a node's flash was erased, before it comes back",
        "flash erased",
    )
    add_record_command(
        commands,
        "clear-tamper",
        "end a node's held tamper once it has been checked",
        "mount checked",
    )
    commands.add_parser(
        "make-server-key",
        help="make the server's signing key, once, on the machine it runs on (server/README.md)",
    )
    add_gap_report(commands)
    args = parser.parse_args(argv)
    if args.command == "gap-report" and args.end <= args.start:
        parser.error("gap-report: --end must be after --start")
    return args
