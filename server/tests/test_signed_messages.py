"""Tests of the server's first three checks on each reading (docs/data-schema.md,
Server checks): unknown_id, malformed, and bad_signature, with the schema's
test vector and the node key file."""

import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from heimdall_server.checks import Accepted, NodeKeys, ReadingChecker, Reason, Rejected
from heimdall_server.jws import HEADER
from heimdall_server.nodes import Nodes
from tests.check_helpers import (
    BASE64URL,
    TOPIC,
    VECTOR_PUBLIC_KEY,
    VECTOR_READING,
    VECTOR_TS,
    body,
    reason_of,
    signed,
)
from tests.fake_node import FakeNode, base64url

# The test vector


def vector_checker() -> ReadingChecker:
    """A checker that knows node-01 by the test vector's key."""
    key = serialization.load_pem_public_key(VECTOR_PUBLIC_KEY)
    return ReadingChecker(NodeKeys({"node-01": key}), Nodes())


def test_the_schema_test_vector_is_accepted():
    """The schema's signed example reading passes every check and keeps each value."""
    result = vector_checker().check(TOPIC, VECTOR_READING.encode(), VECTOR_TS)
    assert isinstance(result, Accepted), result
    reading = result.reading
    assert (reading.node, reading.boot, reading.seq) == ("node-01", 3, 51204)
    assert (reading.ts, reading.up_ms) == (VECTOR_TS, 9015000)
    assert (reading.p_hpa, reading.temp_c, reading.tilt_deg) == (1009.842, 21.63, 0.2)
    assert (reading.armed, reading.tamper) == (True, False)
    assert reading.jws == VECTOR_READING


@pytest.mark.parametrize("index", range(len(VECTOR_READING)))
def test_the_test_vector_is_rejected_after_any_one_character_change(index):
    """Changing any one character, the dots included, makes the message fail
    a check. That includes the last character of each part, whose low bits
    base64url decoders often ignore: a part must be written exactly one way."""
    original = VECTOR_READING[index]
    replacement = "A" if original != "A" else "B"
    changed = VECTOR_READING[:index] + replacement + VECTOR_READING[index + 1 :]
    result = vector_checker().check(TOPIC, changed.encode(), VECTOR_TS)
    assert isinstance(result, Rejected), f"accepted after changing character {index}"


def test_every_other_character_at_the_end_of_the_signature_is_rejected():
    """The signature's last character carries 2 bits of the signature and 4
    padding bits. Each of the 63 other characters is refused, not only the one
    the test above tries, so no padding-only change slips through."""
    checker = vector_checker()
    stem, last = VECTOR_READING[:-1], VECTOR_READING[-1]
    for replacement in BASE64URL.replace(last, ""):
        result = checker.check(TOPIC, (stem + replacement).encode(), VECTOR_TS)
        assert isinstance(result, Rejected), f"accepted with last character {replacement!r}"


# 1. unknown_id


def test_a_node_with_no_public_key_is_unknown_id(checker, node):
    """A reading on the topic of a node the server has no key for drops as unknown_id."""
    result = checker.check("heimdall/v1/node/node-02/reading", signed(node, body(node)), 0)
    assert reason_of(result) == Reason.UNKNOWN_ID
    assert result.node == "unknown"
    assert "node-02" in result.detail


def test_a_topic_id_outside_the_node_id_rules_is_unknown_id(checker, node):
    """An id the schema could never give a node, such as one with capitals or
    control codes, drops as unknown_id, and the detail shows it escaped."""
    result = checker.check("heimdall/v1/node/Node\x1b[2J/reading", signed(node, body(node)), 0)
    assert reason_of(result) == Reason.UNKNOWN_ID
    assert result.node == "unknown"
    assert "\x1b" not in result.detail


# 2. malformed


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"only.two",
        b"one.too.many.parts",
        b"eyJhbGciOiJIUzI1NiJ9.e30.AAAA",  # header {"alg":"HS256"}
        b"eyJhbGciOiJub25lIn0.e30.",  # header {"alg":"none"}
        "eyJhbGciOiJFUzI1NiJ9.e30.é".encode(),  # not ASCII
        b"eyJhbGciOiJFUzI1NiJ9.e3+.AAAA",  # + is base64, not base64url
        b"eyJhbGciOiJFUzI1NiJ9.e30=.AAAA",  # = padding is not allowed
        b"eyJhbGciOiJFUzI1NiJ9.e30 .AAAA",
        b"eyJhbGciOiJFUzI1NiJ9.e30.A",  # one character is not whole bytes
    ],
)
def test_messages_not_in_compact_jws_form_are_malformed(checker, payload):
    """Anything but three base64url parts with the fixed ES256 header is malformed."""
    assert reason_of(checker.check(TOPIC, payload, 0)) == Reason.MALFORMED


def test_a_signature_that_is_not_64_bytes_is_malformed(checker, node):
    """The signature must be r then s, 32 bytes each: 63 or 65 bytes is malformed."""
    good = signed(node, body(node)).decode()
    signing_input = good.rsplit(".", 1)[0]
    for size in (63, 65):
        payload = f"{signing_input}.{base64url(bytes(size))}".encode()
        assert reason_of(checker.check(TOPIC, payload, 0)) == Reason.MALFORMED


# 3. bad_signature


def test_a_reading_signed_by_another_key_is_bad_signature(checker, node):
    """A well-formed reading signed by any key but the node's own drops as bad_signature."""
    impostor = FakeNode()
    result = checker.check(TOPIC, signed(impostor, body(impostor)), 0)
    assert reason_of(result) == Reason.BAD_SIGNATURE


def test_a_body_changed_after_signing_is_bad_signature(checker, node):
    """Swapping in another body under the node's own signature drops as bad_signature."""
    header, _, signature = signed(node, body(node)).decode().split(".")
    other = base64url(json.dumps(body(node, p_hpa=900.0), separators=(",", ":")).encode())
    payload = f"{header}.{other}.{signature}".encode()
    assert reason_of(checker.check(TOPIC, payload, 0)) == Reason.BAD_SIGNATURE


def test_a_signature_of_zeros_is_bad_signature(checker, node):
    """r and s of 0 are not a valid ECDSA signature for any message."""
    signing_input = signed(node, body(node)).decode().rsplit(".", 1)[0]
    payload = f"{signing_input}.{base64url(bytes(64))}".encode()
    assert reason_of(checker.check(TOPIC, payload, 0)) == Reason.BAD_SIGNATURE


# Node keys


def write_key(folder: Path, name: str, key: ec.EllipticCurvePublicKey) -> Path:
    """Writes a public key as a PEM file with the given name and returns its path."""
    path = folder / name
    path.write_bytes(
        key.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    return path


def test_a_key_file_names_its_node(tmp_path, node):
    """keys/node-01.pub is node-01's key: the file name gives the node id."""
    keys = NodeKeys.from_file(write_key(tmp_path, "node-01.pub", node.public_key))
    assert keys.nodes == ("node-01",)
    assert keys.get("node-01") is not None
    assert keys.get("node-02") is None


def test_the_schema_test_vector_key_loads_as_node_01(tmp_path):
    """The schema's PEM public key loads, as a file the chip's key will be written to in step 4."""
    path = tmp_path / "node-01.pub"
    path.write_bytes(VECTOR_PUBLIC_KEY)
    keys = NodeKeys.from_file(path)
    result = ReadingChecker(keys, Nodes()).check(TOPIC, VECTOR_READING.encode(), VECTOR_TS)
    assert isinstance(result, Accepted)


@pytest.mark.parametrize(
    "contents",
    [
        b"not a key\n",
        b"",
        ec.generate_private_key(ec.SECP384R1())
        .public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo),
    ],
)
def test_a_key_file_that_is_not_a_p256_public_key_is_refused(tmp_path, contents):
    """A file that holds no PEM public key, or a key on another curve, is refused by name."""
    path = tmp_path / "node-01.pub"
    path.write_bytes(contents)
    with pytest.raises(ValueError, match="node-01.pub"):
        NodeKeys.from_file(path)


def test_a_key_file_whose_name_is_not_a_node_id_is_refused(tmp_path, node):
    """The file name must be a node id the schema allows, such as node-01.pub."""
    with pytest.raises(ValueError, match="Node_01.pub"):
        NodeKeys.from_file(write_key(tmp_path, "Node_01.pub", node.public_key))


def test_a_missing_key_file_is_refused_by_name(tmp_path):
    """No file at the path is a clear error naming it."""
    with pytest.raises(ValueError, match="node-01.pub"):
        NodeKeys.from_file(tmp_path / "node-01.pub")


def test_the_header_constant_is_es256():
    """The fixed header is the base64url of {"alg":"ES256"}, as the schema says."""
    assert HEADER == base64url(b'{"alg":"ES256"}')
