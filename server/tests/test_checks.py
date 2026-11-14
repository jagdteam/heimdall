"""Tests of the server's last four checks on each reading (docs/data-schema.md,
Server checks): bad_body, duplicate, replay, and bad_time, and the order of all seven."""

import json

import pytest

from heimdall_server.checks import Accepted, Reason
from heimdall_server.store import NodePosition
from tests.check_helpers import (
    DAY,
    REMOVE,
    SECOND,
    TOPIC,
    accept,
    body,
    reason_of,
    signed,
)
from tests.fake_node import FakeNode

# 4. bad_body


@pytest.mark.parametrize(
    "raw",
    [b"not json", b"[1,2,3]", b'"text"', b"\xff\xfe", b"{"],
)
def test_a_signed_body_that_is_not_a_json_object_is_bad_body(checker, node, raw):
    """A correctly signed body that is not one JSON object drops as bad_body."""
    assert reason_of(checker.check(TOPIC, signed(node, raw), 0)) == Reason.BAD_BODY


@pytest.mark.parametrize(
    "raw",
    ['{"v":1,"seq":' + "1" * 5000 + "}", "[" * 100_000],
)
def test_a_body_json_cannot_read_is_bad_body_rather_than_an_error(checker, node, raw):
    """A whole number of more than 4300 digits, or arrays nested too deep, make
    Python's JSON reader raise rather than return; that drops as bad_body,
    since an error in the checks would stop the server on the same message every restart."""
    assert reason_of(checker.check(TOPIC, signed(node, raw), 0)) == Reason.BAD_BODY


@pytest.mark.parametrize(
    "changes",
    [
        {"v": 2},
        {"v": True},  # Python counts True as 1; JSON true is not the number 1
        {"v": 1.0},
        {"v": REMOVE},
        {"seq": REMOVE},
        {"p_hpa": REMOVE},
        {"tamper": REMOVE},
        {"seq": "5"},
        {"seq": 5.5},
        {"boot": True},
        {"ts": None},
        {"p_hpa": "1009.842"},
        {"temp_c": None},
        {"tilt_deg": "0.2"},
        {"armed": "true"},
        {"tamper": 0},
        {"node": 1},
        {"node": "node-02"},  # differs from the topic's node-01
        {"seq": -1},
        {"boot": -1},
        {"seq": 2**63},  # more than InfluxDB's 64-bit integers hold
    ],
)
def test_a_body_with_a_missing_or_wrong_field_is_bad_body(checker, node, changes):
    """A signed body with a wrong version, a missing field, a value of the
    wrong kind or out of range, or another node's id drops as bad_body."""
    fields = body(node, **changes)
    result = checker.check(TOPIC, signed(node, fields), fields.get("ts", 0) or 0)
    assert reason_of(result) == Reason.BAD_BODY, changes


@pytest.mark.parametrize("value", [b"NaN", b"Infinity", b"-Infinity", b"1e999"])
def test_a_pressure_that_is_not_a_finite_number_is_bad_body(checker, node, value):
    """Python's JSON reader takes NaN, Infinity, and an overflowing 1e999, but
    InfluxDB would skip such a field, so they drop as bad_body."""
    raw = node.reading_body().replace(b"1009.842", value)
    ts = json.loads(node.reading_body())["ts"]
    assert reason_of(checker.check(TOPIC, signed(node, raw), ts)) == Reason.BAD_BODY


def test_a_null_tilt_and_an_unknown_field_are_accepted(checker, node):
    """tilt_deg may be null while unarmed, and receivers ignore fields they do
    not know (docs/data-schema.md, Conventions)."""
    fields = body(node, tilt_deg=None, armed=False, extra="ignored")
    result = checker.check(TOPIC, signed(node, fields), fields["ts"])
    assert isinstance(result, Accepted), result
    assert result.reading.tilt_deg is None


def test_a_whole_number_pressure_is_accepted(checker, node):
    """A node may send 1010 for 1010.000; it is still a number, so it passes.
    The store writes every decimal as a float."""
    fields = body(node, p_hpa=1010)
    assert isinstance(checker.check(TOPIC, signed(node, fields), fields["ts"]), Accepted)


# 5. duplicate and 6. replay


def test_the_same_boot_and_seq_as_the_last_accepted_is_duplicate(checker, nodes, node):
    """A QoS 1 resend of the last accepted reading drops as duplicate."""
    fields = body(node)
    payload = signed(node, fields)
    now = fields["ts"]
    accept(checker, nodes, payload, now)
    assert reason_of(checker.check(TOPIC, payload, now)) == Reason.DUPLICATE


def test_an_older_seq_or_boot_is_replay(checker, nodes, node):
    """A reading behind the last accepted, by seq in the same boot or by an
    older boot whatever its seq, drops as replay."""
    first = body(node)
    second = body(node)
    now = second["ts"]
    accept(checker, nodes, signed(node, second), now)
    assert reason_of(checker.check(TOPIC, signed(node, first), now)) == Reason.REPLAY
    older_boot = body(node, boot=0, seq=10_000)
    assert reason_of(checker.check(TOPIC, signed(node, older_boot), now)) == Reason.REPLAY


def test_a_newer_boot_with_a_lower_seq_is_accepted(checker, nodes, node):
    """After a reboot seq starts over at 0, and boot first decides the order."""
    now = body(node)["ts"]
    accept(checker, nodes, signed(node, body(node, boot=3, seq=500)), now)
    assert isinstance(checker.check(TOPIC, signed(node, body(node, boot=4, seq=0)), now), Accepted)


def test_a_reading_taken_before_the_nodes_latest_reset_is_replay(checker, nodes, node):
    """After an operator reset, a reading stamped before it drops as replay,
    even with nothing accepted yet, and one stamped at or after it passes."""
    reset = body(node)["ts"]
    nodes.start_from("node-01", NodePosition(last=None, reset_ms=reset))
    before = body(node, ts=reset - 1)
    assert reason_of(checker.check(TOPIC, signed(node, before), reset)) == Reason.REPLAY
    at_reset = body(node, ts=reset)
    assert isinstance(checker.check(TOPIC, signed(node, at_reset), reset), Accepted)


def test_where_a_node_left_off_is_restored_at_start(checker, nodes, node):
    """Given the last accepted (boot, seq) read back from InfluxDB, a resend of
    it is duplicate and anything older is replay, as before a restart."""
    nodes.start_from("node-01", NodePosition(last=(3, 7), reset_ms=None))
    now = body(node)["ts"]
    assert reason_of(checker.check(TOPIC, signed(node, body(node, boot=3, seq=7)), now)) == (
        Reason.DUPLICATE
    )
    assert reason_of(checker.check(TOPIC, signed(node, body(node, boot=3, seq=6)), now)) == (
        Reason.REPLAY
    )
    assert isinstance(checker.check(TOPIC, signed(node, body(node, boot=3, seq=8)), now), Accepted)


def test_checking_alone_never_moves_where_a_node_left_off(checker, nodes, node):
    """check() only decides. A reading counts as the last accepted only once
    the caller records it, after storing it (decision 0016), so a reading that
    could not be stored is not a duplicate when the broker sends it again."""
    fields = body(node)
    payload = signed(node, fields)
    assert isinstance(checker.check(TOPIC, payload, fields["ts"]), Accepted)
    assert isinstance(checker.check(TOPIC, payload, fields["ts"]), Accepted)


# 7. bad_time


def test_a_reading_more_than_60_s_ahead_is_bad_time(checker, node):
    """ts more than 60 s ahead of the server clock drops; exactly 60 s ahead passes."""
    now = body(node)["ts"]
    late = body(node, ts=now + 60 * SECOND + 1)
    assert reason_of(checker.check(TOPIC, signed(node, late), now)) == Reason.BAD_TIME
    edge = body(node, ts=now + 60 * SECOND)
    assert isinstance(checker.check(TOPIC, signed(node, edge), now), Accepted)


def test_a_reading_more_than_7_days_old_is_bad_time(checker, node):
    """ts more than 7 days old drops; exactly 7 days old passes, as a reading
    buffered through a long outage may be."""
    now = body(node)["ts"]
    old = body(node, ts=now - 7 * DAY - 1)
    assert reason_of(checker.check(TOPIC, signed(node, old), now)) == Reason.BAD_TIME
    edge = body(node, ts=now - 7 * DAY)
    assert isinstance(checker.check(TOPIC, signed(node, edge), now), Accepted)


# The order of the checks


def test_the_first_failing_check_gives_the_reason(checker, nodes, node):
    """When a message fails several checks, the schema's order decides the reason."""
    impostor = FakeNode()
    not_json = signed(impostor, b"not json")
    # Unknown node and a bad signature: unknown_id comes first.
    other_topic = "heimdall/v1/node/node-02/reading"
    assert reason_of(checker.check(other_topic, not_json, 0)) == Reason.UNKNOWN_ID
    # A bad signature over a body that is not JSON: bad_signature comes first.
    assert reason_of(checker.check(TOPIC, not_json, 0)) == Reason.BAD_SIGNATURE
    # A resend that is also far too old: duplicate comes first.
    old = body(node, ts=1)
    accept(checker, nodes, signed(node, old), 1)
    assert reason_of(checker.check(TOPIC, signed(node, old), 30 * DAY)) == Reason.DUPLICATE
