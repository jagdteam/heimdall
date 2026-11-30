"""The operator's record commands (server/README.md): reset-node, after a
node's flash is erased, and clear-tamper, to end a node's held tamper once it
has been checked (ADR 0006). Each writes one point to InfluxDB now and needs
only the InfluxDB settings; clear-tamper also reads NODE_PUBLIC_KEY_PATH, to
refuse a node the server has no key for."""

import getpass
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from heimdall_server.checks import NodeKeys
from heimdall_server.settings import InfluxSettings, SettingsError, node_key_path, read_env
from heimdall_server.store import Store, StoreError

log = logging.getLogger("heimdall_server")

# When a clear takes effect, for the line clear-tamper prints.
TAKES_EFFECT = "a running server takes it up within 5 s, and a stopped one when it starts"


def reset_node(env_file: Path, node: str, why: str) -> int:
    """Writes a node_reset for the node now, with the reason, and returns the
    exit code: 0 once InfluxDB has it, 1 when the settings are refused or
    InfluxDB cannot take it."""
    write = partial(Store.write_reset, node=node, reason=why)
    return record(env_file, write, f"reset {node}", f"({why})")


def clear_tamper(env_file: Path, node: str, why: str) -> int:
    """Writes a node_tamper_clear for the node now, with the reason and the
    operator's login on this machine, and returns the exit code: 0 once
    InfluxDB has it, 1 when the settings are refused, the node has no key (a
    typo such as node-1 would otherwise clear nothing and still say so), the
    login cannot be told, or InfluxDB cannot take it."""
    try:
        env = read_env(env_file)
        keys = NodeKeys.from_file(node_key_path(env, env_file.resolve().parent))
    except ValueError as error:  # SettingsError is a ValueError too
        log.error("NODE_PUBLIC_KEY_PATH: %s", error)
        return 1
    if node not in keys.nodes:
        known = ", ".join(keys.nodes)
        log.error("%s has no key; the server has keys for %s (NODE_PUBLIC_KEY_PATH)", node, known)
        return 1
    try:
        by = getpass.getuser()
    except OSError as error:
        log.error("cannot tell which login is clearing the tamper: %s", error)
        return 1
    write = partial(Store.write_tamper_clear, node=node, reason=why, by=by)
    return record(env_file, write, f"cleared tamper on {node}", f"by {by} ({why}); {TAKES_EFFECT}")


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
