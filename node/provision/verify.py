"""Checks a JWS printed by the provisioning program's SIGN TEST against a public key file.

Usage: python verify.py keys/node-01.pub <JWS>
Needs the `cryptography` package (the server's dev dependencies include it).
Prints OK and exits 0 when the ES256 signature verifies; prints why and exits 1 otherwise.
"""

import base64
import re
import sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

HEADER = "eyJhbGciOiJFUzI1NiJ9"  # base64url of {"alg":"ES256"}


B64URL = re.compile(r"[A-Za-z0-9_-]*")


def b64url_decode(text: str) -> bytes:
    """Decodes canonical unpadded base64url, as the server does: refuses any other character,
    a length of 1 mod 4, and encodings with stray bits (more than one text for the same bytes)."""
    if not B64URL.fullmatch(text) or len(text) % 4 == 1:
        raise ValueError("not unpadded base64url")
    data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if base64.urlsafe_b64encode(data).decode("ascii").rstrip("=") != text:
        raise ValueError("not canonical base64url")
    return data


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 1
    with open(sys.argv[1], "rb") as file:
        key = serialization.load_pem_public_key(file.read())
    if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name != "secp256r1":
        print("FAIL: the key file holds no P-256 public key")
        return 1
    parts = sys.argv[2].strip().split(".")
    if len(parts) != 3 or parts[0] != HEADER:
        print("FAIL: not a three-part ES256 JWS")
        return 1
    try:
        signature = b64url_decode(parts[2])
        body = b64url_decode(parts[1])
    except ValueError as error:
        print(f"FAIL: {error}")
        return 1
    if len(signature) != 64:
        print(f"FAIL: signature is {len(signature)} bytes, not 64")
        return 1
    r = int.from_bytes(signature[:32], "big")
    s = int.from_bytes(signature[32:], "big")
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    try:
        key.verify(encode_dss_signature(r, s), signing_input, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        print("FAIL: the signature does not verify against this key")
        return 1
    print("OK: signature verifies; body:", body.decode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
