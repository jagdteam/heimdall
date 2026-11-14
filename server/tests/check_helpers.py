"""Shared setup for the tests of the server's checks (test_checks.py and
test_signed_messages.py): the schema's test vector, a fake node and a checker
that knows its key, and helpers that build and sign reading bodies. conftest.py
registers this file, so its fixtures reach both test files."""

import json

import pytest

from heimdall_server.checks import Accepted, NodeKeys, ReadingChecker, Reason, Rejected
from heimdall_server.nodes import Nodes
from heimdall_server.store import Reading
from tests.fake_node import FakeNode

TOPIC = "heimdall/v1/node/node-01/reading"

# The schema's test vector (docs/data-schema.md, Test vector): a throwaway
# node key and the example reading signed with it.
VECTOR_PUBLIC_KEY = b"""-----BEGIN PUBLIC KEY-----
MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEUF1nSPTPo8gJPYGApB2HZVXflvAj
I6jOSZ4/dxJKZzHkMuC7gYxglaL/Sxpr/sk6t+NBZv1K0onaj27g4Uh8iw==
-----END PUBLIC KEY-----
"""
VECTOR_READING = ".".join(
    [
        "eyJhbGciOiJFUzI1NiJ9",
        "eyJ2IjoxLCJub2RlIjoibm9kZS0wMSIsImJvb3QiOjMsInNlcSI6NTEyMDQsInRzIjoxNzk0MjEyMzQ1Njc4LCJ1"
        "cF9tcyI6OTAxNTAwMCwicF9ocGEiOjEwMDkuODQyLCJ0ZW1wX2MiOjIxLjYzLCJ0aWx0X2RlZyI6MC4yLCJhcm1l"
        "ZCI6dHJ1ZSwidGFtcGVyIjpmYWxzZX0",
        "79JZIcLpTQR-cMv1iXUeVfQDEGKlNfoQWRvPJ54WUW_OWepNvoyNfQ2EKcshod4fhh4ihmtpaWsPHzcFV6UQnQ",
    ]
)
# The vector reading's ts, so the time check passes when "now" is when it was taken.
VECTOR_TS = 1794212345678

# Every character a base64url part may hold.
BASE64URL = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"

SECOND = 1000
DAY = 24 * 3600 * SECOND


@pytest.fixture
def node() -> FakeNode:
    """A fake node-01 with a fresh key."""
    return FakeNode()


@pytest.fixture
def nodes() -> Nodes:
    """The server's memory of each node, empty, as at a first start."""
    return Nodes()


@pytest.fixture
def checker(node: FakeNode, nodes: Nodes) -> ReadingChecker:
    """Checks readings against the fake node's public key."""
    return ReadingChecker(NodeKeys({"node-01": node.public_key}), nodes)


def body(fake: FakeNode, **changes: object) -> dict:
    """The fake node's next reading body as a dict, with the given fields
    changed; a value of REMOVE drops that field."""
    fields = json.loads(fake.reading_body())
    for name, value in changes.items():
        if value is REMOVE:
            del fields[name]
        else:
            fields[name] = value
    return fields


REMOVE = object()


def signed(node: FakeNode, fields: dict | str | bytes) -> bytes:
    """Signs a body as the node would and returns the message as MQTT payload
    bytes. A dict is written as compact JSON; text and bytes are signed as they are."""
    if isinstance(fields, dict):
        raw = json.dumps(fields, separators=(",", ":")).encode()
    elif isinstance(fields, str):
        raw = fields.encode()
    else:
        raw = fields
    return node.sign(raw).encode()


def reason_of(result: Accepted | Rejected) -> Reason | None:
    """The reject reason, or None when the reading was accepted."""
    return result.reason if isinstance(result, Rejected) else None


def accept(checker: ReadingChecker, nodes: Nodes, payload: bytes, now: int) -> Reading:
    """Checks a reading that must pass, records it as accepted, and returns it."""
    result = checker.check(TOPIC, payload, now)
    assert isinstance(result, Accepted), result
    nodes.accepted(result.reading)
    return result.reading
