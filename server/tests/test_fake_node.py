"""Tests that the fake node's messages have the shape docs/data-schema.md
defines, so every other test that uses it is testing against the real format."""

import base64
import json

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

from tests.fake_node import JWS_HEADER, FakeNode


def decode_base64url(text: str) -> bytes:
    """Decodes base64url that may lack its = padding."""
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def verify(message: str, public_key: ec.EllipticCurvePublicKey) -> None:
    """Checks a compact JWS the way the schema's Server side section says to,
    raising InvalidSignature when it does not verify."""
    header, body, signature = message.split(".")
    raw = decode_base64url(signature)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    public_key.verify(der, f"{header}.{body}".encode("ascii"), ec.ECDSA(hashes.SHA256()))


def test_message_is_three_parts_with_the_fixed_header_and_a_64_byte_signature():
    """A message is header.body.signature: the fixed ES256 header and a 64-byte r||s signature."""
    message = FakeNode().next_reading()
    parts = message.split(".")
    assert len(parts) == 3
    assert parts[0] == JWS_HEADER
    assert len(decode_base64url(parts[2])) == 64


def test_message_verifies_against_the_nodes_public_key():
    """A message checks out against the public key of the node that signed it."""
    node = FakeNode()
    verify(node.next_reading(), node.public_key)


def test_one_changed_character_in_the_body_fails_verification():
    """Changing one character of the body breaks the signature."""
    node = FakeNode()
    header, body, signature = node.next_reading().split(".")
    changed = body[:10] + ("A" if body[10] != "A" else "B") + body[11:]
    with pytest.raises(InvalidSignature):
        verify(f"{header}.{changed}.{signature}", node.public_key)


def test_another_nodes_key_fails_verification():
    """A message does not check out against a different node's key."""
    with pytest.raises(InvalidSignature):
        verify(FakeNode().next_reading(), FakeNode().public_key)


def test_body_is_compact_json_with_every_reading_field():
    """The body is JSON with no spaces and every reading field of the data schema, in order."""
    body_bytes = decode_base64url(FakeNode(boot=3).next_reading().split(".")[1])
    assert b" " not in body_bytes
    body = json.loads(body_bytes)
    assert list(body) == [
        "v", "node", "boot", "seq", "ts", "up_ms",
        "p_hpa", "temp_c", "tilt_deg", "armed", "tamper",
    ]  # fmt: skip
    assert body["v"] == 1
    assert body["node"] == "node-01"
    assert body["boot"] == 3


def test_seq_starts_at_zero_and_counts_each_reading():
    """seq is 0 for the first reading and goes up by 1 with each one after it."""
    node = FakeNode()
    bodies = [decode_base64url(node.next_reading().split(".")[1]) for _ in range(3)]
    seqs = [json.loads(body)["seq"] for body in bodies]
    assert seqs == [0, 1, 2]
