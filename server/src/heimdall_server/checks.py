"""The server's seven checks on each reading, in the order docs/data-schema.md
(Server checks) gives them. The first that fails drops the message, with that reason.

check() only decides: it never stores, acks, or changes what it remembers of
a node. The caller stores the reading or the drop, then records it in Nodes
and acks (decision 0016 in the team brain).
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from heimdall_server import jws
from heimdall_server.nodes import Nodes
from heimdall_server.reading_fields import INTEGER_FIELDS, wanted_kind
from heimdall_server.store import NODE_ID, Reading
from heimdall_server.text import printable

# Every node's reading topic; the middle level is the node id.
READING_TOPIC = re.compile(r"heimdall/v1/node/([^/]*)/reading")

# The node tag of a drop whose topic names no node with a key (docs/data-schema.md, InfluxDB).
UNKNOWN_NODE = "unknown"

# The fields a reading body must hold, besides v (docs/data-schema.md, Reading).
READING_FIELDS = (
    "node",
    "boot",
    "seq",
    "ts",
    "up_ms",
    "p_hpa",
    "temp_c",
    "tilt_deg",
    "armed",
    "tamper",
)

# The largest integer InfluxDB stores: a counter or time above it could never
# be written, and the store would retry it forever.
LARGEST_INTEGER = 2**63 - 1

# How far ahead of the server clock, and how far behind, a reading's ts may be, in ms.
MOST_AHEAD_MS = 60 * 1000
MOST_BEHIND_MS = 7 * 24 * 3600 * 1000


class Reason(StrEnum):
    """Why a message was dropped, as the schema names it."""

    UNKNOWN_ID = "unknown_id"
    MALFORMED = "malformed"
    BAD_SIGNATURE = "bad_signature"
    BAD_BODY = "bad_body"
    DUPLICATE = "duplicate"
    REPLAY = "replay"
    BAD_TIME = "bad_time"


@dataclass(frozen=True)
class Accepted:
    """A reading that passed every check."""

    reading: Reading


@dataclass(frozen=True)
class Rejected:
    """A dropped message: the node it is counted against (unknown when the
    topic names no node with a key), why, and a detail for the log, safe to print."""

    node: str
    reason: Reason
    detail: str


class NodeKeys:
    """Each node's public key, by node id."""

    def __init__(self, keys: Mapping[str, ec.EllipticCurvePublicKey]) -> None:
        """Holds the given keys."""
        self._keys = dict(keys)

    @classmethod
    def from_file(cls, path: Path) -> "NodeKeys":
        """Loads one node's P-256 public key from a PEM file named after the
        node, such as keys/node-01.pub. Raises ValueError naming the file when
        it is missing, its name is not a node id, or it holds no P-256 public key."""
        node = path.name.removesuffix(".pub")
        if not path.name.endswith(".pub") or not NODE_ID.fullmatch(node):
            raise ValueError(f"{path.name} must be named after its node, such as node-01.pub")
        try:
            key = serialization.load_pem_public_key(path.read_bytes())
        except FileNotFoundError as error:
            raise ValueError(f"no node public key at {path}") from error
        except ValueError as error:
            raise ValueError(f"{path} holds no PEM public key: {error}") from error
        if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name != "secp256r1":
            raise ValueError(f"{path} is not a P-256 public key")
        return cls({node: key})

    @property
    def nodes(self) -> tuple[str, ...]:
        """The ids of every node with a key."""
        return tuple(self._keys)

    def get(self, node: str) -> ec.EllipticCurvePublicKey | None:
        """The node's public key, or None when the server has none for it."""
        return self._keys.get(node)


class BodyError(ValueError):
    """The body is not a reading the schema allows. The message says why."""


class ReadingChecker:
    """Runs the seven checks on each received reading."""

    def __init__(self, keys: NodeKeys, nodes: Nodes) -> None:
        """Checks against the given keys and what the server remembers of each node."""
        self._keys = keys
        self._nodes = nodes

    def check(self, topic: str, payload: bytes, now_ms: int) -> Accepted | Rejected:
        """Runs the checks on one message, with the server clock at now_ms
        (UTC milliseconds), and returns the reading or the first failure."""
        match = READING_TOPIC.fullmatch(topic)
        node = match.group(1) if match else ""
        key = self._keys.get(node) if NODE_ID.fullmatch(node) else None
        if key is None:
            shown = printable(node.encode())
            return Rejected(UNKNOWN_NODE, Reason.UNKNOWN_ID, f"no public key for node {shown!r}")
        try:
            parts = jws.split(payload)
        except jws.MalformedError as error:
            return Rejected(node, Reason.MALFORMED, str(error))
        if not jws.verifies(key, parts):
            return Rejected(node, Reason.BAD_SIGNATURE, "the signature does not verify")
        try:
            reading = parse_body(parts.body, node, payload.decode("ascii"))
        except BodyError as error:
            return Rejected(node, Reason.BAD_BODY, str(error))
        return self._check_order_and_time(reading, now_ms)

    def _check_order_and_time(self, reading: Reading, now_ms: int) -> Accepted | Rejected:
        """Runs checks 5 to 7 on a signed, well-formed reading: duplicate,
        replay, and bad_time, against the node's last accepted reading and latest reset."""
        record = self._nodes.record(reading.node)
        position = (reading.boot, reading.seq)
        shown = f"(boot {reading.boot}, seq {reading.seq})"
        if record.last is not None and position == record.last:
            return Rejected(reading.node, Reason.DUPLICATE, f"{shown} is the last accepted")
        if record.last is not None and position < record.last:
            last = f"(boot {record.last[0]}, seq {record.last[1]})"
            return Rejected(reading.node, Reason.REPLAY, f"{shown} is older than {last}")
        if record.reset_ms is not None and reading.ts < record.reset_ms:
            detail = f"ts {reading.ts} is before the node's reset at {record.reset_ms}"
            return Rejected(reading.node, Reason.REPLAY, detail)
        if reading.ts > now_ms + MOST_AHEAD_MS:
            detail = f"ts {reading.ts} is more than 60 s ahead of the server clock {now_ms}"
            return Rejected(reading.node, Reason.BAD_TIME, detail)
        if reading.ts < now_ms - MOST_BEHIND_MS:
            detail = f"ts {reading.ts} is more than 7 days before the server clock {now_ms}"
            return Rejected(reading.node, Reason.BAD_TIME, detail)
        return Accepted(reading)


def json_object(body: bytes) -> dict:
    """Reads a verified body as a v1 JSON object, raising BodyError when it is
    not JSON, not an object, or its v is not 1. Readings and drone states share it."""
    try:
        fields = json.loads(body)
    # ValueError covers JSONDecodeError, bad UTF-8, and a whole number of more
    # than 4300 digits; RecursionError is arrays or objects nested too deep.
    except (ValueError, RecursionError) as error:
        raise BodyError(f"the body is not JSON: {error}") from error
    if not isinstance(fields, dict):
        raise BodyError("the body is not a JSON object")
    version = fields.get("v")
    # type() rather than isinstance(), since Python counts true as the integer 1.
    if type(version) is not int or version != 1:
        raise BodyError(f"v must be 1, not {printable(repr(version).encode())}")
    return fields


def parse_body(body: bytes, topic_node: str, message: str) -> Reading:
    """Reads a verified body as a reading, raising BodyError when it is not a
    JSON object, v is not 1, a field is missing, of the wrong kind, or out of
    range, or its node is not the topic's. Unknown fields are ignored."""
    fields = json_object(body)
    missing = [name for name in READING_FIELDS if name not in fields]
    if missing:
        raise BodyError(f"missing {', '.join(missing)}")
    for name in READING_FIELDS:
        value = fields[name]
        wanted = wanted_kind(name, value)
        if wanted:
            raise BodyError(f"{name} must be {wanted}, not {printable(repr(value).encode())}")
        if name in INTEGER_FIELDS and not 0 <= value <= LARGEST_INTEGER:
            raise BodyError(f"{name} must be from 0 to {LARGEST_INTEGER}, not {value}")
    if fields["node"] != topic_node:
        shown = printable(fields["node"].encode())
        raise BodyError(f"node {shown!r} is not the topic's {topic_node!r}")
    return Reading(**{name: fields[name] for name in READING_FIELDS}, jws=message)
