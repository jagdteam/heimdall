"""Tests of the server's signed ack (docs/data-schema.md, Ack) and of the
server's own key: the schema's example ack verifies, the server's acks verify
against its public key, and the key files are made and loaded safely."""

import json
import stat

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from heimdall_server import jws
from heimdall_server.__main__ import main
from heimdall_server.acks import AckSigner, ack_body, load_server_key, make_server_key
from heimdall_server.state import NodeState
from heimdall_server.store import Reading

# The schema's test vector (docs/data-schema.md, Test vector): a throwaway
# server key and the example ack signed with it.
VECTOR_SERVER_KEY = b"""-----BEGIN PUBLIC KEY-----
MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE4O51SStUBhvr+PwJDMJmDV0yEM1c
7/T/G4/w9jh6d4kaTzrkgx3xSqQ49U2o01L0hbVWci2GqxjlBCe902iGtg==
-----END PUBLIC KEY-----
"""
VECTOR_ACK = ".".join(
    [
        "eyJhbGciOiJFUzI1NiJ9",
        "eyJ2IjoxLCJub2RlIjoibm9kZS0wMSIsImJvb3QiOjMsInNlcSI6NTEyMDQsInN0YXRlIjoib2sifQ",
        "EkiJSiIIuvJjkneexUCaHATjnLH2OgIal0Glktg9XL3spkVc2J1YJJxLvfq8OP9UQ4VBHR19S5RyQBf1N3BvRQ",
    ]
)
# The schema's example ack body, byte for byte.
EXAMPLE_ACK_BODY = b'{"v":1,"node":"node-01","boot":3,"seq":51204,"state":"ok"}'


def example_reading() -> Reading:
    """The schema's example reading, accepted."""
    return Reading(
        node="node-01",
        boot=3,
        seq=51204,
        ts=1794212345678,
        up_ms=9015000,
        p_hpa=1009.842,
        temp_c=21.63,
        tilt_deg=0.2,
        armed=True,
        tamper=False,
        jws="header.body.signature",
    )


def test_the_schemas_example_ack_verifies_against_its_server_key():
    """The schema's signed example ack checks out against the example server key."""
    key = serialization.load_pem_public_key(VECTOR_SERVER_KEY)
    parts = jws.split(VECTOR_ACK.encode())
    assert jws.verifies(key, parts)
    assert parts.body == EXAMPLE_ACK_BODY


def test_the_ack_body_is_the_schemas_byte_for_byte():
    """The ack body copies node, boot, and seq from the reading and adds the
    state, as compact JSON in the schema's field order."""
    assert ack_body(example_reading(), NodeState.OK) == EXAMPLE_ACK_BODY


def test_an_ack_carries_the_state_it_is_given():
    """Every state goes into the ack by its schema name."""
    for state in NodeState:
        body = json.loads(ack_body(example_reading(), state))
        assert body["state"] == state.value


def test_a_signed_ack_verifies_against_the_servers_public_key():
    """The server's ack goes to the node's ack topic and verifies against the
    server's public key, as the node's firmware checks it."""
    private_key = ec.generate_private_key(ec.SECP256R1())
    topic, message = AckSigner(private_key).ack(example_reading(), NodeState.OK)
    assert topic == "heimdall/v1/node/node-01/ack"
    parts = jws.split(message.encode())
    assert jws.verifies(private_key.public_key(), parts)
    assert parts.body == EXAMPLE_ACK_BODY


def test_an_ack_does_not_verify_against_another_key():
    """Another key's ack fails, so a broker login alone cannot make a valid ack."""
    _, message = AckSigner(ec.generate_private_key(ec.SECP256R1())).ack(
        example_reading(), NodeState.OK
    )
    other = ec.generate_private_key(ec.SECP256R1()).public_key()
    assert not jws.verifies(other, jws.split(message.encode()))


def test_signing_a_body_gives_the_schemas_form():
    """sign() writes the fixed header, the body, and a 64-byte r || s signature."""
    private_key = ec.generate_private_key(ec.SECP256R1())
    message = jws.sign(private_key, b'{"v":1}')
    parts = jws.split(message.encode())
    assert message.startswith(jws.HEADER + ".")
    assert parts.body == b'{"v":1}'
    assert len(parts.signature) == 64


# The server's key files


def test_making_the_server_key_writes_a_private_file_only_its_owner_can_read(tmp_path):
    """make_server_key writes the private key readable by its owner only, and
    the matching public key as PEM."""
    private_path, public_path = tmp_path / "server.pem", tmp_path / "server.pub"
    make_server_key(private_path, public_path)
    assert stat.S_IMODE(private_path.stat().st_mode) == 0o600
    private_key = load_server_key(private_path)
    public_key = serialization.load_pem_public_key(public_path.read_bytes())
    assert public_key.public_numbers() == private_key.public_key().public_numbers()
    assert b"PRIVATE" not in public_path.read_bytes()


@pytest.mark.parametrize("existing", ["server.pem", "server.pub"])
def test_making_the_server_key_never_overwrites_a_key(tmp_path, existing):
    """A key already there is never replaced: the node's firmware holds the
    public key, so a new one would break every node until it is reflashed."""
    (tmp_path / existing).write_text("already here\n")
    with pytest.raises(FileExistsError, match=existing):
        make_server_key(tmp_path / "server.pem", tmp_path / "server.pub")
    assert (tmp_path / existing).read_text() == "already here\n"
    missing = {"server.pem", "server.pub"} - {existing}
    assert not (tmp_path / missing.pop()).exists()


def test_a_missing_server_key_is_refused_by_name(tmp_path):
    """No file at the path is a clear error naming it."""
    with pytest.raises(ValueError, match="server.pem"):
        load_server_key(tmp_path / "server.pem")


@pytest.mark.parametrize(
    "contents",
    [
        b"not a key\n",
        VECTOR_SERVER_KEY,  # a public key where the private one should be
        ec.generate_private_key(ec.SECP384R1()).private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    ],
)
def test_a_server_key_file_that_is_not_a_p256_private_key_is_refused(tmp_path, contents):
    """A file with no PEM private key, or a key on another curve, is refused by name."""
    path = tmp_path / "server.pem"
    path.write_bytes(contents)
    with pytest.raises(ValueError, match="server.pem"):
        load_server_key(path)


def test_the_make_server_key_command_makes_the_key_once(tmp_path, monkeypatch, capsys):
    """python -m heimdall_server make-server-key writes the private key where
    SERVER_PRIVATE_KEY_PATH says and keys/server.pub next to the env file, and
    a second run refuses, leaving both as they were."""
    monkeypatch.delenv("SERVER_PRIVATE_KEY_PATH", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("SERVER_PRIVATE_KEY_PATH=keys/server.pem\n")
    assert main(["--env-file", str(env_file), "make-server-key"]) == 0
    private_path, public_path = tmp_path / "keys" / "server.pem", tmp_path / "keys" / "server.pub"
    private_key = load_server_key(private_path)
    public_key = serialization.load_pem_public_key(public_path.read_bytes())
    assert public_key.public_numbers() == private_key.public_key().public_numbers()
    assert str(public_path) in capsys.readouterr().out
    before = private_path.read_bytes()
    assert main(["--env-file", str(env_file), "make-server-key"]) == 1
    assert private_path.read_bytes() == before


def test_make_server_key_on_a_fresh_clone_says_where_the_key_is(tmp_path, monkeypatch, caplog):
    """With keys/server.pub committed but no private key, as on a fresh clone,
    the command refuses, writes nothing, and says to copy the real key or use
    the stand-in's throwaway one."""
    monkeypatch.delenv("SERVER_PRIVATE_KEY_PATH", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("SERVER_PRIVATE_KEY_PATH=keys/server.pem\n")
    (tmp_path / "keys").mkdir()
    (tmp_path / "keys" / "server.pub").write_text("the committed key\n")
    assert main(["--env-file", str(env_file), "make-server-key"]) == 1
    assert not (tmp_path / "keys" / "server.pem").exists()
    assert "copy it from there" in caplog.text
    assert "python -m tests.stand_in_node" in caplog.text
