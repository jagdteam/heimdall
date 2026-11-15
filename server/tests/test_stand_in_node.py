"""Tests that the stand-in node (tests/stand_in_node.py) sends what it says it
sends: run through the server's checks, each message gets the outcome the
stand-in tells the operator to expect."""

import secrets
import time

import pytest

from heimdall_server.acks import load_server_key
from heimdall_server.checks import Accepted, NodeKeys, ReadingChecker, Reason, Rejected
from heimdall_server.nodes import Nodes
from heimdall_server.settings import SettingsError
from tests.fake_node import FakeNode
from tests.stand_in_node import GAP_S, messages, node_password, write_key, write_server_key

TOPIC = "heimdall/v1/node/node-01/reading"
# A made-up password, new each run, as test_settings.py makes its own.
TEST_PASSWORD = secrets.token_hex(8)


def outcomes(node: FakeNode) -> list[str]:
    """Runs every stand-in message through the server's checks, recording each
    accepted reading as the pipeline does, and returns each outcome as the
    reason it was dropped, or "accepted"."""
    nodes = Nodes()
    checker = ReadingChecker(NodeKeys({"node-01": node.public_key}), nodes)
    seen = []
    for _expect, message in messages(node, wait=lambda seconds: None):
        result = checker.check(TOPIC, message.encode("ascii"), time.time_ns() // 1_000_000)
        if isinstance(result, Accepted):
            nodes.accepted(result.reading)
            seen.append("accepted")
        else:
            assert isinstance(result, Rejected)
            seen.append(result.reason)
    return seen


def test_the_server_accepts_three_readings_then_drops_the_resend_and_the_tampered_copy():
    assert outcomes(FakeNode(boot=7)) == [
        "accepted",
        "accepted",
        "accepted",
        Reason.DUPLICATE,
        Reason.BAD_SIGNATURE,
    ]


def test_each_message_says_what_the_server_should_do_with_it():
    expected = [expect for expect, _message in messages(FakeNode(boot=7), wait=lambda s: None)]
    assert expected[0].startswith("accepted node-01 boot 7 seq 0")
    assert expected[2].startswith("accepted node-01 boot 7 seq 2")
    assert "duplicate" in expected[3]
    assert "bad_signature" in expected[4]


def test_readings_are_sent_five_seconds_apart_as_the_node_sends_them():
    waits = []
    list(messages(FakeNode(), wait=waits.append))
    assert waits == [GAP_S, GAP_S]
    assert GAP_S == 5


def test_the_key_file_is_the_stand_ins_public_key_outside_the_repo(tmp_path):
    node = FakeNode()
    key_file = write_key(node, tmp_path)
    assert key_file.read_bytes() == node.public_key_pem()
    assert key_file.name == "node-01.pub"
    assert NodeKeys.from_file(key_file).get("node-01") is not None


def test_the_server_key_is_a_throwaway_in_the_folder_not_the_repos(tmp_path):
    """The stand-in makes its own server key, so a fresh clone can run the
    server, and keys/server.pub is never touched."""
    server_key = write_server_key(tmp_path)
    assert server_key == tmp_path / "server.pem"
    assert (tmp_path / "server.pub").is_file()
    assert server_key.stat().st_mode & 0o077 == 0
    assert load_server_key(server_key).curve.name == "secp256r1"


def test_each_run_makes_a_new_server_key(tmp_path):
    first = write_server_key(tmp_path / "first").read_bytes()
    second = write_server_key(tmp_path / "second").read_bytes()
    assert first != second


@pytest.mark.parametrize("value", ["", "change-me"])
def test_a_missing_or_placeholder_node_password_is_refused(value):
    with pytest.raises(SettingsError, match="MQTT_NODE_01_PASSWORD"):
        node_password({"MQTT_NODE_01_PASSWORD": value})


def test_the_node_password_is_read_from_the_env():
    assert node_password({"MQTT_NODE_01_PASSWORD": TEST_PASSWORD}) == TEST_PASSWORD
