"""Tests of the two signed messages the server sends the drone laptop
(docs/data-schema.md, Server to drone laptop): node state and drone altitude
are built byte for byte as the schema's examples, with the schema's field
order and rounding, and each is signed with the server's key, the same one
that signs the node's acks, on its own topic."""

import json

from cryptography.hazmat.primitives.asymmetric import ec

from heimdall_server import jws
from heimdall_server.acks import AckSigner
from heimdall_server.altitude import Altitude
from heimdall_server.laptop_messages import LaptopMessages, altitude_body, node_state_body
from heimdall_server.state import NodeState

# The schema's example node state and drone altitude, byte for byte.
EXAMPLE_NODE_STATE = b'{"v":1,"node":"node-01","ts":1794212350000,"state":"tamper","age_s":2.3}'
EXAMPLE_ALTITUDE = (
    b'{"v":1,"drone":"tello-01","ts":1794212345702,"alt_m":0.665,"corrected":true,'
    b'"ceiling_margin_m":2.335,"ceiling_alert":false}'
)


def test_the_schemas_example_node_state():
    """The schema's example node state comes out byte for byte."""
    body = node_state_body("node-01", 1_794_212_350_000, NodeState.TAMPER, 2.3)
    assert body == EXAMPLE_NODE_STATE


def test_a_node_with_no_reading_has_a_null_age():
    """Before a node's first reading since its reset, age_s is null, not left out."""
    body = node_state_body("node-01", 1_794_212_350_000, NodeState.STALE, None)
    assert json.loads(body) == {
        "v": 1,
        "node": "node-01",
        "ts": 1_794_212_350_000,
        "state": "stale",
        "age_s": None,
    }


def test_the_age_is_kept_to_the_millisecond():
    """age_s is to the millisecond: a float's tail past it is dropped, not shown."""
    body = node_state_body("node-01", 1_794_212_350_000, NodeState.OK, 4.0010000000000003)
    assert json.loads(body)["age_s"] == 4.001
    assert b'"age_s":4.001}' in body


def test_the_schemas_example_altitude():
    """The schema's example altitude comes out byte for byte, its heights to 3 decimals."""
    altitude = Altitude(0.66528, True, 2.33472, False)
    assert altitude_body("tello-01", 1_794_212_345_702, altitude) == EXAMPLE_ALTITUDE


def test_the_ceiling_alert_is_judged_on_the_unrounded_margin():
    """A margin just under 0.5 m shows as 0.5 and still comes with the alert,
    as the schema says, since only the server compares it with the margin."""
    altitude = Altitude(2.5004, True, 0.4996, True)
    fields = json.loads(altitude_body("tello-01", 1_794_212_345_702, altitude))
    assert fields["ceiling_margin_m"] == 0.5
    assert fields["ceiling_alert"] is True


def test_a_whole_height_is_still_a_number_with_a_decimal_point():
    """A whole-metre height is written as 1.0, so it never reads as an int."""
    altitude = Altitude(1.0, False, 2.0, False)
    body = altitude_body("tello-01", 1_794_212_345_702, altitude)
    assert b'"alt_m":1.0,' in body
    assert b'"ceiling_margin_m":2.0,' in body


def signed_fields(key: ec.EllipticCurvePrivateKey, message: str) -> dict:
    """The body of a signed message, once its signature checks out against key's public half."""
    parts = jws.split(message.encode("ascii"))
    assert jws.verifies(key.public_key(), parts)
    return json.loads(parts.body)


def test_a_node_state_is_signed_with_the_servers_key_on_its_own_topic():
    """The node state goes on heimdall/v1/node/<node>/state, signed with the server's key."""
    key = ec.generate_private_key(ec.SECP256R1())
    messages = LaptopMessages(AckSigner(key))
    topic, message = messages.node_state("node-01", 1_794_212_350_000, NodeState.OK, 1.5)
    assert topic == "heimdall/v1/node/node-01/state"
    assert signed_fields(key, message) == {
        "v": 1,
        "node": "node-01",
        "ts": 1_794_212_350_000,
        "state": "ok",
        "age_s": 1.5,
    }


def test_an_altitude_is_signed_with_the_servers_key_on_its_own_topic():
    """The altitude goes on heimdall/v1/drone/<drone>/altitude, signed with the server's key."""
    key = ec.generate_private_key(ec.SECP256R1())
    messages = LaptopMessages(AckSigner(key))
    altitude = Altitude(0.66528, True, 2.33472, False)
    topic, message = messages.altitude("tello-01", 1_794_212_345_702, altitude)
    assert topic == "heimdall/v1/drone/tello-01/altitude"
    assert signed_fields(key, message) == json.loads(EXAMPLE_ALTITUDE)


def test_another_key_does_not_verify_the_servers_messages():
    """A message checked against any key but the server's does not verify."""
    key = ec.generate_private_key(ec.SECP256R1())
    other = ec.generate_private_key(ec.SECP256R1())
    _, message = LaptopMessages(AckSigner(key)).node_state("node-01", 1, NodeState.OK, 0.0)
    assert not jws.verifies(other.public_key(), jws.split(message.encode("ascii")))
