"""Tests of contracts/v1 against the server's own code (decision 0005 in the
team brain): each valid message's body matches its schema and its signature
verifies, each broken case fails the server's checks for its stated reason,
and the fake node's readings match the reading schema and verify.

The checks are the server's own (checks.py and jws.py), never a copy, so a
fixture and the server can only agree by both following the schema."""

import json
import re

import pytest
from cryptography.hazmat.primitives import serialization

from heimdall_server import jws
from heimdall_server.acks import ack_body
from heimdall_server.checks import (
    MOST_AHEAD_MS,
    MOST_BEHIND_MS,
    Accepted,
    NodeKeys,
    ReadingChecker,
    Reason,
    Rejected,
)
from heimdall_server.nodes import Nodes
from heimdall_server.state import NodeState
from heimdall_server.store import NodePosition
from tests.contract_helpers import (
    BROKEN,
    CONTRACTS,
    VECTORS,
    broken_cases,
    case_reason,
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


@pytest.mark.parametrize(
    "now_ms", [VECTOR_TS - MOST_AHEAD_MS, VECTOR_TS + MOST_BEHIND_MS], ids=["60s-ahead", "7d-old"]
)
def test_the_reading_vector_passes_at_the_edges_of_the_time_window(now_ms):
    """A ts exactly 60 s ahead of the server clock, or exactly 7 days behind
    it, is still on time; the bad_time cases are each 1 ms or more past those edges."""
    keys = NodeKeys.from_file(VECTORS / "node-01.pub")
    result = ReadingChecker(keys, Nodes()).check(
        READING_TOPIC, vector_message("reading").encode(), now_ms
    )
    assert isinstance(result, Accepted), result


# The broken cases: at least one per reject reason, named <reason>-<what>.json

# A broken case's file name: its reason, then what is wrong, in lower case words joined by -.
CASE_NAME = re.compile(r"[a-z_]+-[a-z0-9]+(-[a-z0-9]+)*\.json")


def test_every_broken_case_is_named_after_its_reason_and_what_is_wrong():
    """Each case file is named <reason>-<what>.json, such as bad_time-61s-ahead.json."""
    for case_file in broken_cases():
        assert CASE_NAME.fullmatch(case_file.name), case_file.name


def test_there_is_at_least_one_broken_case_for_each_reject_reason():
    """Every reason the server drops a reading for has a case, and every case
    is for a reason the server has."""
    assert {case_reason(case) for case in broken_cases()} == set(Reason)


def server_with_case_state(case: dict) -> tuple[ReadingChecker, Nodes]:
    """The server's checks, with the case's node key, and its memory of the
    node: the node's latest reset from the case's reset_ms, if it gives one."""
    nodes = Nodes()
    if case.get("reset_ms") is not None:
        nodes.start_from("node-01", NodePosition(last=None, reset_ms=case["reset_ms"]))
    return ReadingChecker(NodeKeys.from_file(BROKEN / "node-01.pub"), nodes), nodes


@pytest.mark.parametrize("case_file", broken_cases(), ids=lambda case: case.stem)
def test_each_broken_case_fails_for_its_stated_reason(case_file):
    """The server accepts every message the case sends first, then drops its
    last message with exactly the reason the case states, and no other."""
    case = json.loads(case_file.read_text())
    assert case["reason"] == case_reason(case_file)
    checker, nodes = server_with_case_state(case)
    for parts in case["before"]:
        earlier = checker.check(case["topic"], join(parts).encode(), case["now_ms"])
        assert isinstance(earlier, Accepted), earlier
        nodes.accepted(earlier.reading)
    result = checker.check(case["topic"], join(case["message"]).encode(), case["now_ms"])
    assert isinstance(result, Rejected), f"{case_file.name} was accepted"
    assert result.reason == case["reason"], result


def verified_case_body(case_name: str) -> bytes:
    """The body of a broken case's message, after checking that it verifies
    against the case key, so only the body is wrong."""
    case = json.loads((BROKEN / case_name).read_text())
    key = NodeKeys.from_file(BROKEN / "node-01.pub").get("node-01")
    parts = jws.split(join(case["message"]).encode())
    assert jws.verifies(key, parts)
    return parts.body


def test_the_renamed_field_case_also_fails_the_reading_schema():
    """A signed body missing temp_c is refused by the reading schema too, so
    the schema and the server agree on what a reading is."""
    body = verified_case_body("bad_body-renamed-field.json")
    assert not validator("reading").is_valid(json.loads(body))


def test_the_float_seq_case_passes_the_schema_but_not_the_server():
    """A signed body with "seq":51204.0 passes the reading schema, since JSON
    Schema counts 3.0 as an integer, and only the server's check drops it
    (contracts/v1/README.md, What a schema cannot check)."""
    body = verified_case_body("bad_body-float-seq.json")
    assert b'"seq":51204.0,' in body
    assert validator("reading").is_valid(json.loads(body))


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
