"""Checks the signature on a message from the server, a compact JWS with ES256
(docs/data-schema.md, Signing): header.body.signature, each part base64url
without = padding. The laptop only checks; it never signs a message in this
module.

The header is compared as a fixed string and never parsed, so no message can
choose its own algorithm. The signature covers the body's exact bytes, so the
body is verified before it is decoded as JSON.
"""

import base64
import binascii
import re
from dataclasses import dataclass
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

# base64url of {"alg":"ES256"}: the only header any message may carry.
HEADER = "eyJhbGciOiJFUzI1NiJ9"
# An ES256 signature: r then s, 32 bytes each, big-endian.
SIGNATURE_BYTES = 64
# One base64url part: only the 64 base64url characters, no = padding.
PART = re.compile(r"[A-Za-z0-9_-]*")


class MalformedError(ValueError):
    """The message is not three base64url parts, has another header, or its
    signature is not 64 bytes. The message says which."""


@dataclass(frozen=True)
class Parts:
    """A message split up: the bytes the signature covers (header, dot, body
    part, as sent), the body's own bytes, and the 64-byte signature."""

    signing_input: bytes
    body: bytes
    signature: bytes


def _encode(data: bytes) -> str:
    """base64url without = padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _decode(part: str, name: str) -> bytes:
    """Decodes one base64url part, refusing anything but the one way to write
    those bytes. Decoders ignore the unused low bits of a part's last
    character, so without this a changed last character could still decode to
    the same bytes and keep its signature valid."""
    if not PART.fullmatch(part):
        raise MalformedError(f"the {name} is not base64url")
    try:
        data = base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
    except (binascii.Error, ValueError) as error:
        raise MalformedError(f"the {name} is not base64url: {error}") from error
    if _encode(data) != part:
        raise MalformedError(f"the {name} is not written the one way base64url writes its bytes")
    return data


def split(message: bytes) -> Parts:
    """Splits a received message into its parts. Raises MalformedError when it
    is not ASCII, not exactly three parts, has another header, or its
    signature is not 64 bytes."""
    try:
        text = message.decode("ascii")
    except UnicodeDecodeError as error:
        raise MalformedError("the message is not ASCII text") from error
    pieces = text.split(".")
    if len(pieces) != 3:
        raise MalformedError(f"the message has {len(pieces)} parts, not 3")
    header, body, signature = pieces
    if header != HEADER:
        raise MalformedError('the header is not {"alg":"ES256"}')
    body_bytes = _decode(body, "body")
    signature_bytes = _decode(signature, "signature")
    if len(signature_bytes) != SIGNATURE_BYTES:
        raise MalformedError(f"the signature is {len(signature_bytes)} bytes, not 64")
    return Parts(f"{header}.{body}".encode("ascii"), body_bytes, signature_bytes)


def verifies(key: ec.EllipticCurvePublicKey, parts: Parts) -> bool:
    """True when the signature is the key's ES256 signature of the signing
    input. cryptography wants the signature as DER, so r and s are converted.
    An r or s of 0, or not below the curve's order, never verifies."""
    r = int.from_bytes(parts.signature[:32], "big")
    s = int.from_bytes(parts.signature[32:], "big")
    try:
        key.verify(encode_dss_signature(r, s), parts.signing_input, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        return False
    return True


def load_public_key(path: Path) -> ec.EllipticCurvePublicKey:
    """The P-256 public key in the PEM file at path, such as keys/server.pub.
    Raises ValueError naming the file when it is missing or holds no P-256
    public key."""
    try:
        key = serialization.load_pem_public_key(path.read_bytes())
    except OSError as error:
        raise ValueError(f"{path}: cannot read the server's public key: {error}") from error
    except ValueError as error:
        raise ValueError(f"{path} holds no PEM public key: {error}") from error
    if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name != "secp256r1":
        raise ValueError(f"{path} is not a P-256 public key")
    return key
