"""Tests of contracts/v1 against the server's own code (decision 0005 in the
team brain): each valid message's body matches its schema and its signature
verifies, each broken case fails the server's checks for its stated reason,
and the fake node's readings match the reading schema and verify.

The checks are the server's own (checks.py and jws.py), never a copy, so a
fixture and the server can only agree by both following the schema."""

import json

import pytest
from cryptography.hazmat.primitives import serialization

from heimdall_server import jws
from heimdall_server.acks import ack_body
from heimdall_server.checks import Accepted, NodeKeys, ReadingChecker, Reason, Rejected
from heimdall_server.nodes import Nodes
from heimdall_server.state import NodeState
from tests.contract_helpers import (
    BROKEN,
    CONTRACTS,
    VECTORS,
    broken_cases,
    join,
    validator,
    vector_message,
)
from tests.fake_node import FakeNode

# The reading vector's ts, used as the server clock so the time check passes.
VECTOR_TS = 1794212345678
READING_TOPIC = "heimdall/v1/node/node-01/reading"


def verified_body(message: str, key_file: str) -> bytes:
    """Splits a message with the server's JWS code, requires its signature to
    verify against the public key in the vectors folder, and returns its body."""
    key = serialization.load_pem_public_key((VECTORS / key_file).read_bytes())
    parts = jws.split(message.encode("ascii"))
    assert jws.verifies(key, parts), f"the signature does not verify against {key_file}"
    return parts.body


# The doc's signed test vectors


def test_the_reading_vector_verifies_and_its_body_matches_the_reading_schema():
    """The signed reading verifies against the vector node key, and its body,
    decoded only after the check, is a valid reading."""
    body = verified_body(vector_message("reading"), "node-01.pub")
    validator("reading").validate(json.loads(body))


def test_the_reading_vector_passes_every_server_check():
    """The server's seven checks accept the vector reading, as the doc says a
    working verifier must."""
    keys = NodeKeys.from_file(VECTORS / "node-01.pub")
    result = ReadingChecker(keys, Nodes()).check(
        READING_TOPIC, vector_message("reading").encode(), VECTOR_TS
    )
    assert isinstance(result, Accepted), result


def test_the_ack_vector_verifies_and_its_body_matches_the_ack_schema():
    """The signed ack verifies against the vector server key, and its body is a valid ack."""
    body = verified_body(vector_message("ack"), "server.pub")
    validator("ack").validate(json.loads(body))


def test_the_server_builds_the_ack_vector_body_byte_for_byte():
    """The ack the server would send for the vector reading with state ok has
    exactly the vector ack's body bytes, so the node can check the server's acks."""
    keys = NodeKeys.from_file(VECTORS / "node-01.pub")
    result = ReadingChecker(keys, Nodes()).check(
        READING_TOPIC, vector_message("reading").encode(), VECTOR_TS
    )
    assert isinstance(result, Accepted), result
    assert ack_body(result.reading, NodeState.OK) == verified_body(
        vector_message("ack"), "server.pub"
    )


# One broken case per reject reason


def test_there_is_one_broken_case_for_each_reject_reason():
    """Every reason the server drops a reading for has its own case, named after it."""
    assert sorted(case.stem for case in broken_cases()) == sorted(reason for reason in Reason)


@pytest.mark.parametrize("case_file", broken_cases(), ids=lambda case: case.stem)
def test_each_broken_case_fails_for_its_stated_reason(case_file):
    """The server accepts every message the case sends first, then drops its
    last message with exactly the reason the case states, and no other."""
    case = json.loads(case_file.read_text())
    assert case["reason"] == case_file.stem
    nodes = Nodes()
    checker = ReadingChecker(NodeKeys.from_file(BROKEN / "node-01.pub"), nodes)
    for parts in case["before"]:
        earlier = checker.check(case["topic"], join(parts).encode(), case["now_ms"])
        assert isinstance(earlier, Accepted), earlier
        nodes.accepted(earlier.reading)
    result = checker.check(case["topic"], join(case["message"]).encode(), case["now_ms"])
    assert isinstance(result, Rejected), f"{case_file.name} was accepted"
    assert result.reason == case["reason"], result


def test_the_bad_body_case_also_fails_the_reading_schema():
    """The bad_body case's body, which verifies, is refused by the reading
    schema too, so the schema and the server agree on what a reading is."""
    case = json.loads((BROKEN / "bad_body.json").read_text())
    key = NodeKeys.from_file(BROKEN / "node-01.pub").get("node-01")
    parts = jws.split(join(case["message"]).encode())
    assert jws.verifies(key, parts)
    assert not validator("reading").is_valid(json.loads(parts.body))


# The fake node


def test_the_fake_nodes_readings_match_the_reading_schema_and_verify():
    """Every reading the tests' fake node makes is a valid, verifying reading,
    so the server's other tests run on messages the contract allows."""
    node = FakeNode()
    reading_schema = validator("reading")
    for _ in range(3):
        parts = jws.split(node.next_reading().encode("ascii"))
        assert jws.verifies(node.public_key, parts)
        reading_schema.validate(json.loads(parts.body))


# No secrets


def test_contracts_hold_no_private_key():
    """Every key in contracts/v1 is a public key: no file holds a private key block."""
    for path in CONTRACTS.rglob("*"):
        if path.is_file():
            assert "PRIVATE KEY" not in path.read_text(), f"{path} holds a private key"
