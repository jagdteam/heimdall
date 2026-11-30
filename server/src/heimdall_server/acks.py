"""The server's signed ack to a node (docs/data-schema.md, Ack), and the
server's own P-256 key that signs it.

The node shows REF OK only while it holds a valid ack with state ok, so the
ack is signed: anyone with a broker login could otherwise light the green LED.
The private key stays on the server's machine, in a gitignored file; only the
public key is committed, as keys/server.pub, and built into the node's firmware.
"""

import json
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from heimdall_server import jws
from heimdall_server.state import NodeState
from heimdall_server.store import Reading

# The topic of a node's acks; only the server may publish there (infra/mosquitto/acl).
ACK_TOPIC = "heimdall/v1/node/{node}/ack"

# Read and write for the file's owner only.
OWNER_ONLY = 0o600


def ack_body(reading: Reading, state: NodeState) -> bytes:
    """The ack body for an accepted reading: v, the reading's node, boot, and
    seq, and the node's state, as compact JSON in the schema's field order."""
    body = {"v": 1, "node": reading.node, "boot": reading.boot, "seq": reading.seq}
    body["state"] = state.value
    return json.dumps(body, separators=(",", ":")).encode("ascii")


class AckSigner:
    """Signs acks with the server's private key, and anything else the server
    signs with it, such as its messages to the drone laptop (laptop_messages.py)."""

    def __init__(self, key: ec.EllipticCurvePrivateKey) -> None:
        """Signs with the given P-256 private key."""
        self._key = key

    def ack(self, reading: Reading, state: NodeState) -> tuple[str, str]:
        """The signed ack for an accepted reading with the node's state: the
        topic to publish it on and the compact JWS message."""
        topic = ACK_TOPIC.format(node=reading.node)
        return topic, self.sign(ack_body(reading, state))

    def sign(self, body: bytes) -> str:
        """Signs any body bytes with the server's key, as a compact JWS."""
        return jws.sign(self._key, body)


def load_server_key(path: Path) -> ec.EllipticCurvePrivateKey:
    """Loads the server's P-256 private key from a PEM file, raising ValueError
    naming the file when it is missing or holds no unencrypted P-256 private key."""
    try:
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    except FileNotFoundError as error:
        raise ValueError(f"no server private key at {path}") from error
    except (ValueError, TypeError) as error:
        raise ValueError(f"{path} holds no unencrypted PEM private key: {error}") from error
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
        raise ValueError(f"{path} is not a P-256 private key")
    return key


def make_server_key(private_path: Path, public_path: Path) -> None:
    """Makes a new P-256 key: writes the private key to private_path, readable
    by its owner only, and the public key to public_path. Raises
    FileExistsError, writing nothing, when either file is already there, since
    the node's firmware holds the public key and a new one would break every node."""
    for path in (private_path, public_path):
        if path.exists():
            raise FileExistsError(f"{path} is already there; a server key is never replaced")
    key = ec.generate_private_key(ec.SECP256R1())
    private_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    private_path.parent.mkdir(parents=True, exist_ok=True)
    public_path.parent.mkdir(parents=True, exist_ok=True)
    # O_EXCL fails if the file appeared since the check, and the mode is set
    # as it is made, so the private key is never readable by others, even briefly.
    descriptor = os.open(private_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, OWNER_ONLY)
    with os.fdopen(descriptor, "wb") as private_file:
        private_file.write(private_pem)
    public_path.write_bytes(public_pem)


def server_public_path(env_file: Path) -> Path:
    """The server's committed public key: keys/server.pub next to the env file."""
    return env_file.resolve().parent / "keys" / "server.pub"


def missing_key_help(public_path: Path) -> str:
    """What to do with no private key. Once keys/server.pub is committed, the
    real key lives on the server's machine and make-server-key refuses, so a
    fresh clone copies it from there or tries the server with a throwaway key."""
    if not public_path.exists():
        return "make one with python -m heimdall_server make-server-key (server/README.md)"
    return (
        f"{public_path} is already there, so the key was made on the server's machine: "
        "copy it from there, never through git, or to try the server, run the stand-in "
        "node, python -m tests.stand_in_node, which makes a throwaway key (server/README.md)"
    )
