"""The operator's record commands (server/README.md): reset-node, after a
node's flash is erased, and clear-tamper, to end a node's held tamper once it
has been checked (ADR 0006). Each writes one point to InfluxDB now and needs
only the InfluxDB settings."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from heimdall_server.settings import InfluxSettings, SettingsError, read_env
from heimdall_server.store import Store, StoreError

log = logging.getLogger("heimdall_server")


def reset_node(env_file: Path, node: str, why: str) -> int:
    """Writes a node_reset for the node now, with the reason, and returns the
    exit code: 0 once InfluxDB has it, 1 when the settings are refused or
    InfluxDB cannot take it."""
    write = partial(Store.write_reset, node=node, reason=why)
    return record(env_file, write, f"reset {node}", f"({why})")


def clear_tamper(env_file: Path, node: str, why: str) -> int:
    """Writes a node_tamper_clear for the node now, with the reason, and
    returns the exit code as reset_node does."""
    write = partial(Store.write_tamper_clear, node=node, reason=why)
    return record(env_file, write, f"cleared tamper on {node}", f"({why})")


def record(env_file: Path, write: Callable[[Store], int], what: str, then: str) -> int:
    """Writes one operator record with write, which returns its time in UTC
    milliseconds, then prints what, that time, and then. Returns 0 once
    InfluxDB has it, or 1 when the InfluxDB settings are refused or InfluxDB
    cannot take it, logging why."""
    try:
        settings = InfluxSettings.from_env(read_env(env_file))
    except SettingsError as error:
        log.error("%s", error)
        return 1
    with Store(settings) as store:
        try:
            at = write(store)
        except StoreError as error:
            log.error("%s", error)
            return 1
    when = datetime.fromtimestamp(at / 1000, UTC).isoformat(timespec="milliseconds")
    print(f"{what} at {when} {then}", flush=True)
    return 0
