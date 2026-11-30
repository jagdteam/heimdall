"""Each node's state (docs/data-schema.md, Node state): the first of five
checks that matches wins. ok is REF OK, the only state that lights the node's
green LED once it is in a signed ack.
"""

from enum import StrEnum

# How long a dropped message keeps its node rejecting, in ms.
REJECTING_FOR_MS = 60 * 1000

# How old the newest reading may be before its node is stale, in ms: three missed readings.
STALE_AFTER_MS = 15 * 1000


class NodeState(StrEnum):
    """A node's state, in the order the checks run, as the schema names them."""

    REJECTING = "rejecting"
    TAMPER = "tamper"
    STALE = "stale"
    UNARMED = "unarmed"
    OK = "ok"


def state_of(
    last_drop_ms: int | None,
    newest_ts: int | None,
    armed: bool,
    tamper: bool,
    now_ms: int,
) -> NodeState:
    """Works out a node's state at now_ms from when its last counted drop was
    (by the server clock), its newest accepted reading's ts and armed, and
    whether it is tamper: its newest reading says so, or a tamper is held
    until an operator clears it (ADR 0006). With no reading yet, newest_ts is
    None and the node is stale, unless a held tamper comes first."""
    if last_drop_ms is not None and now_ms - last_drop_ms <= REJECTING_FOR_MS:
        return NodeState.REJECTING
    if tamper:
        return NodeState.TAMPER
    if newest_ts is None or now_ms - newest_ts > STALE_AFTER_MS:
        return NodeState.STALE
    if not armed:
        return NodeState.UNARMED
    return NodeState.OK
