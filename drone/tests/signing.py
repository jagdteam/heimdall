"""Signed messages for the tests, made the way the server signs them
(docs/data-schema.md, Signing) with a throwaway P-256 key made in each test
run. The key is never written anywhere, so nothing here is a secret."""

import base64
import json

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

HEADER = "eyJhbGciOiJFUzI1NiJ9"
# A fixed laptop clock, UTC ms, that every sample message's ts is near.
NOW_MS = 1_794_212_350_000


def throwaway_key() -> ec.EllipticCurvePrivateKey:
    """A new P-256 private key, which lives only as long as the test run."""
    return ec.generate_private_key(ec.SECP256R1())


def b64(data: bytes) -> str:
    """base64url without = padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def sign_bytes(key: ec.EllipticCurvePrivateKey, body: bytes, signature_bytes: int = 64) -> str:
    """The compact JWS of body signed with key. signature_bytes other than 64
    cuts or pads the signature, to make a malformed one."""
    signing_input = f"{HEADER}.{b64(body)}"
    r, s = decode_dss_signature(key.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256())))
    raw = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"{signing_input}.{b64((raw + bytes(64))[:signature_bytes])}"


def sign(key: ec.EllipticCurvePrivateKey, body: dict) -> bytes:
    """The message for body as compact JSON, signed with key."""
    return sign_bytes(key, json.dumps(body, separators=(",", ":")).encode()).encode()


def node_state(**changes) -> dict:
    """A node state body that passes every check, with changes applied."""
    body = {"v": 1, "node": "node-01", "ts": NOW_MS, "state": "ok", "age_s": 2.3}
    return body | changes


def altitude(**changes) -> dict:
    """A drone altitude body that passes every check, with changes applied."""
    body = {
        "v": 1,
        "drone": "tello-01",
        "ts": NOW_MS,
        "alt_m": 0.665,
        "corrected": True,
        "ceiling_margin_m": 2.335,
        "ceiling_alert": False,
    }
    return body | changes


NODE_TOPIC = "heimdall/v1/node/node-01/state"
DRONE_TOPIC = "heimdall/v1/drone/tello-01/altitude"
