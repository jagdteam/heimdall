"""Tests for the checks on the server's feed (docs/data-schema.md, Server to
drone laptop): a message is shown only when it is signed by the server's key
and well formed, and is dropped and counted otherwise."""

import json

import pytest

from heimdall_drone.feed import Altitude, FeedChecker, NodeState, Reason, Rejected
from tests.signing import (
    DRONE_TOPIC,
    HEADER,
    NODE_TOPIC,
    NOW_MS,
    altitude,
    b64,
    node_state,
    sign,
    sign_bytes,
    throwaway_key,
)

KEY = throwaway_key()


def checker() -> FeedChecker:
    """A checker that trusts the throwaway key's public half."""
    return FeedChecker(KEY.public_key())


def reason_of(result) -> Reason:
    """The reason a message was dropped; fails the test when it was accepted."""
    assert isinstance(result, Rejected), f"accepted: {result}"
    return result.reason


def test_a_valid_node_state_is_accepted():
    """A signed, well formed node state comes out with every field."""
    result = checker().check(NODE_TOPIC, sign(KEY, node_state()), NOW_MS)
    assert result == NodeState("node-01", NOW_MS, "ok", 2.3)


def test_a_node_state_with_no_age_yet_is_accepted():
    """age_s is null before the node's first reading since the server started."""
    result = checker().check(NODE_TOPIC, sign(KEY, node_state(age_s=None)), NOW_MS)
    assert isinstance(result, NodeState) and result.age_s is None


@pytest.mark.parametrize("state", ["rejecting", "tamper", "stale", "unarmed", "ok"])
def test_every_node_state_the_schema_names_is_accepted(state):
    """The five states of docs/data-schema.md all pass."""
    result = checker().check(NODE_TOPIC, sign(KEY, node_state(state=state)), NOW_MS)
    assert isinstance(result, NodeState) and result.state == state


def test_a_valid_altitude_is_accepted():
    """A signed, well formed altitude comes out with every field."""
    result = checker().check(DRONE_TOPIC, sign(KEY, altitude()), NOW_MS)
    assert result == Altitude("tello-01", NOW_MS, 0.665, True, 2.335, False)


def test_a_whole_number_height_is_accepted_as_a_number():
    """JSON may write 1 for a number; only int fields refuse a decimal point."""
    body = altitude(alt_m=1, ceiling_margin_m=2)
    result = checker().check(DRONE_TOPIC, sign(KEY, body), NOW_MS)
    assert isinstance(result, Altitude) and result.alt_m == 1.0


def test_an_unknown_field_is_ignored():
    """Receivers ignore unknown fields, so adding an optional one keeps v1."""
    result = checker().check(NODE_TOPIC, sign(KEY, node_state(extra="x")), NOW_MS)
    assert isinstance(result, NodeState)


@pytest.mark.parametrize(
    ("part", "reason"),
    [(0, Reason.MALFORMED), (1, Reason.BAD_SIGNATURE), (2, Reason.BAD_SIGNATURE)],
)
def test_one_changed_character_in_any_part_is_dropped(part, reason):
    """The header is compared as a string, and the signature covers the body
    bytes, so a character changed in any part never passes."""
    parts = sign(KEY, node_state()).decode().split(".")
    first = parts[part][0]
    parts[part] = ("A" if first != "A" else "B") + parts[part][1:]
    result = checker().check(NODE_TOPIC, ".".join(parts).encode(), NOW_MS)
    assert reason_of(result) is reason


def test_the_last_character_of_a_part_has_one_spelling_only():
    """A decoder ignores the unused low bits of a part's last character, so
    the same bytes can be spelled two ways; the check refuses the second one."""
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    parts = sign(KEY, node_state()).decode().split(".")
    parts[2] = parts[2][:-1] + alphabet[alphabet.index(parts[2][-1]) ^ 1]
    result = checker().check(NODE_TOPIC, ".".join(parts).encode(), NOW_MS)
    assert reason_of(result) is Reason.MALFORMED


def test_another_header_is_malformed_even_with_a_valid_signature():
    """A message cannot pick its own algorithm: the header is never parsed."""
    header = b64(b'{"alg":"none"}')
    body = b64(json.dumps(node_state()).encode())
    parts = sign(KEY, node_state()).decode().split(".")
    message = f"{header}.{body}.{parts[2]}".encode()
    assert reason_of(checker().check(NODE_TOPIC, message, NOW_MS)) is Reason.MALFORMED


@pytest.mark.parametrize("size", [0, 32, 63, 65, 96])
def test_a_signature_that_is_not_64_bytes_is_malformed(size):
    """ES256 is r then s, 32 bytes each: any other length is malformed."""
    body = b64(json.dumps(node_state()).encode())
    message = f"{HEADER}.{body}.{b64(bytes(size))}".encode()
    assert reason_of(checker().check(NODE_TOPIC, message, NOW_MS)) is Reason.MALFORMED


@pytest.mark.parametrize(
    "message",
    [b"", b"a.b", b"a.b.c.d", "hé.b.c".encode(), b"eyJhbGciOiJFUzI1NiJ9.e30=.AAAA"],
)
def test_a_message_that_is_not_three_base64url_parts_is_malformed(message):
    """Wrong part count, non-ASCII bytes, and = padding are all malformed."""
    assert reason_of(checker().check(NODE_TOPIC, message, NOW_MS)) is Reason.MALFORMED


def test_a_message_signed_by_another_key_is_dropped():
    """Anyone with a broker login could publish; only the server's key passes."""
    stranger = throwaway_key()
    result = checker().check(NODE_TOPIC, sign(stranger, node_state()), NOW_MS)
    assert reason_of(result) is Reason.BAD_SIGNATURE


@pytest.mark.parametrize(
    "body",
    [
        node_state(v=2),
        node_state(v="1"),
        node_state(v=True),
        node_state(v=1.0),
        node_state(node="node-02"),
        node_state(node=1),
        node_state(ts=1794212350000.0),
        node_state(ts=True),
        node_state(ts="1794212350000"),
        node_state(ts=0),
        node_state(state="fine"),
        node_state(state=None),
        node_state(age_s="2"),
        node_state(age_s=True),
        node_state(age_s=-1),
        {k: v for k, v in node_state().items() if k != "age_s"},
        {k: v for k, v in node_state().items() if k != "state"},
    ],
)
def test_a_node_state_with_a_wrong_body_is_dropped(body):
    """Each way a signed node state can break the schema is bad_body."""
    assert reason_of(checker().check(NODE_TOPIC, sign(KEY, body), NOW_MS)) is Reason.BAD_BODY


@pytest.mark.parametrize(
    "body",
    [
        altitude(drone="tello-02"),
        altitude(alt_m="0.6"),
        altitude(alt_m=True),
        altitude(alt_m=None),
        altitude(corrected=1),
        altitude(corrected="true"),
        altitude(ceiling_margin_m=None),
        altitude(ceiling_alert=0),
        altitude(ts=1.5),
        {k: v for k, v in altitude().items() if k != "ceiling_alert"},
        {k: v for k, v in altitude().items() if k != "corrected"},
    ],
)
def test_an_altitude_with_a_wrong_body_is_dropped(body):
    """Each way a signed altitude can break the schema is bad_body."""
    assert reason_of(checker().check(DRONE_TOPIC, sign(KEY, body), NOW_MS)) is Reason.BAD_BODY


@pytest.mark.parametrize("text", ["NaN", "Infinity", "-Infinity"])
def test_a_height_that_is_not_a_finite_number_is_dropped(text):
    """Python's JSON reader takes NaN and Infinity; a height must never be one."""
    body = json.dumps(altitude()).replace("0.665", text).encode()
    message = sign_bytes(KEY, body).encode()
    assert reason_of(checker().check(DRONE_TOPIC, message, NOW_MS)) is Reason.BAD_BODY


@pytest.mark.parametrize("body", [b"not json", b"[1,2]", b'"text"', b"\xff\xfe", b""])
def test_a_body_that_is_not_a_json_object_is_dropped(body):
    """A signed body must be one JSON object."""
    message = sign_bytes(KEY, body).encode()
    assert reason_of(checker().check(NODE_TOPIC, message, NOW_MS)) is Reason.BAD_BODY


@pytest.mark.parametrize(
    "topic",
    [
        "heimdall/v1/node/NODE/state",
        "heimdall/v1/node//state",
        "heimdall/v1/node/node-01/reading",
        "heimdall/v1/drone/tello-01/state",
        "other/v1/node/node-01/state",
    ],
)
def test_a_message_on_a_topic_the_feed_does_not_take_is_dropped(topic):
    """The subscription only delivers the two topics, but the check does not rely on it."""
    assert reason_of(checker().check(topic, sign(KEY, node_state()), NOW_MS)) is Reason.BAD_BODY


def test_the_same_or_an_older_ts_is_a_replay():
    """A ts not newer than the last accepted for that node is a replay."""
    feed = checker()
    assert isinstance(feed.check(NODE_TOPIC, sign(KEY, node_state()), NOW_MS), NodeState)
    assert reason_of(feed.check(NODE_TOPIC, sign(KEY, node_state()), NOW_MS)) is Reason.REPLAY
    older = sign(KEY, node_state(ts=NOW_MS - 1))
    assert reason_of(feed.check(NODE_TOPIC, older, NOW_MS)) is Reason.REPLAY
    newer = sign(KEY, node_state(ts=NOW_MS + 1))
    assert isinstance(feed.check(NODE_TOPIC, newer, NOW_MS), NodeState)


def test_replay_is_tracked_for_the_node_and_the_drone_apart():
    """The node's ts and the drone's ts do not share a counter."""
    feed = checker()
    assert isinstance(feed.check(NODE_TOPIC, sign(KEY, node_state()), NOW_MS), NodeState)
    assert isinstance(feed.check(DRONE_TOPIC, sign(KEY, altitude()), NOW_MS), Altitude)
    other = "heimdall/v1/node/node-02/state"
    assert isinstance(feed.check(other, sign(KEY, node_state(node="node-02")), NOW_MS), NodeState)


@pytest.mark.parametrize("offset_ms", [5001, -5001, 60_000, -3_600_000])
def test_a_ts_more_than_5_s_from_the_clock_is_bad_time(offset_ms):
    """Either way: too far ahead or too far behind the laptop's clock."""
    message = sign(KEY, node_state(ts=NOW_MS + offset_ms))
    assert reason_of(checker().check(NODE_TOPIC, message, NOW_MS)) is Reason.BAD_TIME


@pytest.mark.parametrize("offset_ms", [5000, -5000, 0])
def test_a_ts_within_5_s_of_the_clock_is_accepted(offset_ms):
    """5 s itself is still inside."""
    message = sign(KEY, node_state(ts=NOW_MS + offset_ms))
    assert isinstance(checker().check(NODE_TOPIC, message, NOW_MS), NodeState)


def test_a_dropped_message_does_not_move_the_replay_mark():
    """A bad_time message was never accepted, so a later good one with a
    smaller ts still passes."""
    feed = checker()
    assert reason_of(feed.check(NODE_TOPIC, sign(KEY, node_state(ts=NOW_MS + 9000)), NOW_MS)) is (
        Reason.BAD_TIME
    )
    assert isinstance(feed.check(NODE_TOPIC, sign(KEY, node_state()), NOW_MS), NodeState)


def test_replay_is_checked_before_bad_time():
    """The order is the server's: a message that is both is a replay."""
    feed = checker()
    feed.check(NODE_TOPIC, sign(KEY, node_state()), NOW_MS)
    stale = sign(KEY, node_state())
    assert reason_of(feed.check(NODE_TOPIC, stale, NOW_MS + 60_000)) is Reason.REPLAY


def test_each_drop_is_counted_by_its_reason():
    """The counts say why messages were dropped, and accepted ones are not counted."""
    feed = checker()
    feed.check(NODE_TOPIC, sign(KEY, node_state()), NOW_MS)
    feed.check(NODE_TOPIC, sign(KEY, node_state()), NOW_MS)
    feed.check(NODE_TOPIC, b"junk", NOW_MS)
    feed.check(NODE_TOPIC, b"junk", NOW_MS)
    feed.check(NODE_TOPIC, sign(throwaway_key(), node_state(ts=NOW_MS + 1)), NOW_MS)
    assert dict(feed.drops) == {Reason.REPLAY: 1, Reason.MALFORMED: 2, Reason.BAD_SIGNATURE: 1}


def test_a_failed_message_never_puts_its_body_in_the_detail():
    """What a drop says is safe to log: a forged body's own text never appears."""
    body = b'{"note":"do-not-print-this"}'
    result = checker().check(NODE_TOPIC, sign_bytes(throwaway_key(), body).encode(), NOW_MS)
    assert isinstance(result, Rejected) and "do-not-print-this" not in result.detail
