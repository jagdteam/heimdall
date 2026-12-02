"""The checks on the server's feed to the drone laptop (docs/data-schema.md,
Server to drone laptop): node state and drone altitude, each signed with the
server's key. The laptop checks each message in the order the server checks
drone state: the JWS form (malformed), the signature (bad_signature), the body
(bad_body), then replay and bad_time. A message that fails is dropped and
counted by reason, and never shown.

FeedChecker only decides. It never works out a node state, a correction, or an
alert of its own (decision 0008 in the team brain).
"""

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum

from cryptography.hazmat.primitives.asymmetric import ec

from heimdall_drone import feed_jws

# The two topics the laptop reads; the middle level is the id (docs/data-schema.md, Conventions).
NODE_TOPIC = re.compile(r"heimdall/v1/node/([a-z0-9-]{1,32})/state")
ALTITUDE_TOPIC = re.compile(r"heimdall/v1/drone/([a-z0-9-]{1,32})/altitude")

# The node states the server sends (docs/data-schema.md, Node state).
NODE_STATES = ("rejecting", "tamper", "stale", "unarmed", "ok")

# How far from the laptop's clock a ts may be, either way, in ms.
MOST_OFF_MS = 5000


class Reason(StrEnum):
    """Why a message was dropped, as the schema names it."""

    MALFORMED = "malformed"
    BAD_SIGNATURE = "bad_signature"
    BAD_BODY = "bad_body"
    REPLAY = "replay"
    BAD_TIME = "bad_time"


@dataclass(frozen=True)
class NodeState:
    """A checked node state: the node, when the server worked it out (UTC ms),
    its state, and the age of the node's newest reading in s (None before the
    first one since the server started)."""

    node: str
    ts: int
    state: str
    age_s: float | None


@dataclass(frozen=True)
class Altitude:
    """A checked drone altitude: the drone, the ts of the drone state it is for
    (UTC ms), the height above takeoff in m, whether the node corrected it, the
    room left below the ceiling in m, and the server's ceiling alert."""

    drone: str
    ts: int
    alt_m: float
    corrected: bool
    ceiling_margin_m: float
    ceiling_alert: bool


@dataclass(frozen=True)
class Rejected:
    """A dropped message: why, and a detail for the log. The detail is built
    from fixed text and field names only, so it is safe to print."""

    reason: Reason
    detail: str


class BodyError(ValueError):
    """The body is not a message the schema allows. The message says why,
    without quoting the body."""


def _json_object(body: bytes) -> dict:
    """The body as a JSON object, or BodyError. Python's reader accepts NaN and
    Infinity, which are no number, so those are refused as the body is read."""

    def refuse(name: str) -> float:
        """Called by the reader for NaN, Infinity, and -Infinity."""
        raise ValueError(f"{name} is not allowed")

    try:
        fields = json.loads(body, parse_constant=refuse)
    # ValueError covers bad JSON, bad UTF-8, and a number of more than 4300
    # digits; RecursionError is arrays or objects nested too deep.
    except (ValueError, RecursionError) as error:
        raise BodyError("the body is not JSON") from error
    if not isinstance(fields, dict):
        raise BodyError("the body is not a JSON object")
    return fields


def _require(fields: dict, names: tuple[str, ...]) -> None:
    """BodyError when v is not 1 or a named field is missing."""
    # type() rather than isinstance(), since Python counts true as the integer 1.
    if type(fields.get("v")) is not int or fields["v"] != 1:
        raise BodyError("v must be 1")
    missing = [name for name in names if name not in fields]
    if missing:
        raise BodyError(f"missing {', '.join(missing)}")


def _id(fields: dict, name: str, topic_id: str) -> str:
    """The id field, which must equal the topic's id."""
    if fields[name] != topic_id:
        raise BodyError(f"{name} must be the id in the topic")
    return topic_id


def _whole(fields: dict, name: str) -> int:
    """A field that must be a whole number above 0: an int, not a decimal, not a bool."""
    value = fields[name]
    if type(value) is not int or value <= 0:
        raise BodyError(f"{name} must be a whole number above 0")
    return value


def _number(value: object, name: str) -> float:
    """A JSON number (int or decimal, never a bool) that is finite."""
    if type(value) not in (int, float):
        raise BodyError(f"{name} must be a number")
    try:
        number = float(value)
    except OverflowError as error:
        raise BodyError(f"{name} is too large") from error
    if not math.isfinite(number):
        raise BodyError(f"{name} must be a number")
    return number


def _flag(fields: dict, name: str) -> bool:
    """A field that must be true or false, not 0 or 1."""
    if type(fields[name]) is not bool:
        raise BodyError(f"{name} must be true or false")
    return fields[name]


def parse_node_state(body: bytes, topic_node: str) -> NodeState:
    """A verified body as a node state, or BodyError. Unknown fields are ignored."""
    fields = _json_object(body)
    _require(fields, ("node", "ts", "state", "age_s"))
    node = _id(fields, "node", topic_node)
    ts = _whole(fields, "ts")
    if fields["state"] not in NODE_STATES:
        raise BodyError("state is not one the schema names")
    age = fields["age_s"]
    if age is not None:
        age = _number(age, "age_s")
        if age < 0:
            raise BodyError("age_s must not be negative")
    return NodeState(node, ts, fields["state"], age)


def parse_altitude(body: bytes, topic_drone: str) -> Altitude:
    """A verified body as a drone altitude, or BodyError. Unknown fields are ignored."""
    fields = _json_object(body)
    _require(fields, ("drone", "ts", "alt_m", "corrected", "ceiling_margin_m", "ceiling_alert"))
    return Altitude(
        _id(fields, "drone", topic_drone),
        _whole(fields, "ts"),
        _number(fields["alt_m"], "alt_m"),
        _flag(fields, "corrected"),
        _number(fields["ceiling_margin_m"], "ceiling_margin_m"),
        _flag(fields, "ceiling_alert"),
    )


class FeedChecker:
    """Runs the checks on each message from the server, against the server's
    public key, and remembers the newest ts accepted for each node and drone."""

    def __init__(self, server_key: ec.EllipticCurvePublicKey) -> None:
        """Checks signatures against server_key, the key in keys/server.pub."""
        self._key = server_key
        # The newest ts accepted, by topic: a node's and a drone's are counted apart.
        self._newest: dict[str, int] = {}
        # Messages dropped so far, by reason.
        self.drops: Counter[Reason] = Counter()

    def check(self, topic: str, payload: bytes, now_ms: int) -> NodeState | Altitude | Rejected:
        """Runs the checks on one message with the laptop clock at now_ms (UTC
        ms). Returns the message or the first failure, which is also counted."""
        result = self._check(topic, payload, now_ms)
        if isinstance(result, Rejected):
            self.drops[result.reason] += 1
        return result

    def _check(self, topic: str, payload: bytes, now_ms: int) -> NodeState | Altitude | Rejected:
        """The checks, in the schema's order: form, signature, body, replay, time."""
        try:
            parts = feed_jws.split(payload)
        except feed_jws.MalformedError as error:
            return Rejected(Reason.MALFORMED, str(error))
        if not feed_jws.verifies(self._key, parts):
            return Rejected(Reason.BAD_SIGNATURE, "the signature does not verify")
        try:
            message = self._parse(topic, parts.body)
        except BodyError as error:
            return Rejected(Reason.BAD_BODY, str(error))
        newest = self._newest.get(topic)
        if newest is not None and message.ts <= newest:
            return Rejected(Reason.REPLAY, "ts is not newer than the last accepted")
        if abs(message.ts - now_ms) > MOST_OFF_MS:
            return Rejected(Reason.BAD_TIME, "ts is more than 5 s from the laptop clock")
        self._newest[topic] = message.ts
        return message

    @staticmethod
    def _parse(topic: str, body: bytes) -> NodeState | Altitude:
        """The body as the message its topic names, or BodyError for any other topic."""
        if match := NODE_TOPIC.fullmatch(topic):
            return parse_node_state(body, match.group(1))
        if match := ALTITUDE_TOPIC.fullmatch(topic):
            return parse_altitude(body, match.group(1))
        raise BodyError("the topic is not one this feed takes")
