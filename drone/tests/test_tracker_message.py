"""Tests for the tracker's signed message: what the tracker sends Gjallarhorn
and the check Gjallarhorn runs on each datagram."""

import base64
import json
from pathlib import Path

import pytest

from heimdall_drone.drift.tracker_message import (
    KEY_ENV,
    Refused,
    TrackerKeyError,
    load_key,
    sign_datagram,
    verify_datagram,
    write_body,
)

KEY = bytes(range(32))
NOW = 1_800_000_000_000


def b64(data: bytes) -> str:
    """Unpadded base64url, as the key is written."""
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def datagram(seq: int = 5, ts: int = NOW - 20, key: bytes = KEY, ok: bool = True) -> bytes:
    """A signed message for the frame that arrived at ts, as the tracker sends it."""
    body = write_body(seq, ts, ts + 5, 1.25 if ok else 0.0, -0.5 if ok else 0.0, ok)
    return sign_datagram(body, key)


def refusal(**kwargs) -> str:
    """The reason verify_datagram refuses, or fails the test when it does not."""
    args = {"datagram": datagram(), "key": KEY, "now_ms": NOW} | kwargs
    with pytest.raises(Refused) as caught:
        verify_datagram(**args)
    return caught.value.reason


def test_the_body_is_compact_json_with_the_agreed_fields_in_order():
    """The body is the agreed fields, in the agreed order, with no spaces."""
    body = write_body(0, 1000, 1010, 1.5, -2.0, True)
    assert body == b'{"v":1,"seq":0,"ts":1000,"sent":1010,"dx":1.5,"dy":-2.0,"ok":true}'
    assert list(json.loads(body)) == ["v", "seq", "ts", "sent", "dx", "dy", "ok"]


def test_a_signed_message_verifies_and_gives_its_body():
    """Sign then verify returns the fields sent."""
    body = verify_datagram(datagram(seq=7), KEY, NOW)
    assert body == {
        "v": 1,
        "seq": 7,
        "ts": NOW - 20,
        "sent": NOW - 15,
        "dx": 1.25,
        "dy": -0.5,
        "ok": True,
        "ds": 1.0,
    }


def test_the_signature_is_unpadded_base64url_of_32_bytes():
    """HMAC-SHA256 is 32 bytes, so 43 characters with no padding, after one dot."""
    body, dot, mac = datagram().rpartition(b".")
    assert body.startswith(b"{") and dot == b"." and len(mac) == 43 and b"=" not in mac


def test_an_unread_frame_is_sent_as_not_ok_with_zero_shift():
    """ok false carries dx and dy of 0."""
    body = verify_datagram(datagram(ok=False), KEY, NOW)
    assert (body["ok"], body["dx"], body["dy"]) == (False, 0.0, 0.0)


@pytest.mark.parametrize("position", [0, 10, 40, -3, -1])
def test_one_changed_byte_is_refused(position):
    """A flipped byte in the body or the signature fails the check."""
    data = bytearray(datagram())
    data[position] ^= 0x01
    assert refusal(datagram=bytes(data)) in {"bad_mac", "malformed"}


def test_a_message_signed_with_another_key_is_bad_mac():
    """Unsigned by the right key means refused."""
    assert refusal(datagram=datagram(key=bytes(32))) == "bad_mac"


def test_a_signed_body_changed_after_signing_is_bad_mac():
    """The signature covers the body, so a changed dx fails."""
    body, _, mac = datagram().rpartition(b".")
    assert refusal(datagram=body.replace(b"1.25", b"9.25") + b"." + mac) == "bad_mac"


@pytest.mark.parametrize(
    "data",
    [b"", b"no signature here", b'{"v":1}.', b"{}.!!!!", b"{}.AAAA", b"\xff\xfe.AAAA"],
)
def test_a_datagram_that_is_not_body_dot_signature_is_malformed(data):
    """Anything not shaped body.signature is refused as malformed."""
    assert refusal(datagram=data) == "malformed"


@pytest.mark.parametrize(
    "body",
    [
        b'{"v":2,"seq":0,"ts":1,"sent":1,"dx":0,"dy":0,"ok":true}',
        b'{"v":1,"seq":0,"ts":1,"sent":1,"dx":0,"dy":0}',
        b'{"v":1,"seq":"0","ts":1,"sent":1,"dx":0,"dy":0,"ok":true}',
        b'{"v":1,"seq":0,"ts":1,"sent":1,"dx":0,"dy":0,"ok":1}',
        b'{"v":1,"seq":0,"ts":1,"sent":1,"dx":0,"dy":0,"ok":true,"x":1}',
        b"[1,2,3]",
        b"not json",
    ],
)
def test_a_correctly_signed_body_with_wrong_fields_is_malformed(body):
    """The fields and their types are fixed; a signed body that breaks them is refused."""
    assert refusal(datagram=sign_datagram(body, KEY)) == "malformed"


def test_a_message_older_than_the_limit_is_too_old():
    """Age is now minus the frame's arrival time; over 500 ms by default."""
    assert refusal(datagram=datagram(ts=NOW - 501)) == "too_old"
    assert verify_datagram(datagram(ts=NOW - 500), KEY, NOW)["ts"] == NOW - 500


def test_the_age_limit_can_be_set():
    """Gjallarhorn can ask for a tighter bound than 500 ms."""
    assert refusal(datagram=datagram(ts=NOW - 150), max_age_ms=100) == "too_old"


def test_a_sequence_number_not_above_the_last_is_not_newer():
    """A repeat or an older message is refused; a newer one passes, gaps included."""
    assert refusal(last_seq=5) == "not_newer"
    assert refusal(last_seq=9) == "not_newer"
    assert verify_datagram(datagram(seq=5), KEY, NOW, last_seq=4)["seq"] == 5
    assert verify_datagram(datagram(seq=5), KEY, NOW, last_seq=1)["seq"] == 5
    assert verify_datagram(datagram(seq=0), KEY, NOW, last_seq=None)["seq"] == 0


def test_a_key_of_at_least_32_random_bytes_loads():
    """The key is unpadded base64url in the environment."""
    assert load_key({KEY_ENV: b64(KEY)}) == KEY
    assert load_key({KEY_ENV: b64(bytes(64))}) == bytes(64)


@pytest.mark.parametrize(
    "value",
    [None, "", b64(bytes(31)), "not base64 at all!", b64(KEY) + "=", "a" * 5],
)
def test_a_missing_short_or_invalid_key_is_refused_without_printing_it(value):
    """No key, under 32 bytes, or not unpadded base64url: refused, and the
    message names the variable but never holds the key."""
    environ = {} if value is None else {KEY_ENV: value}
    with pytest.raises(TrackerKeyError) as caught:
        load_key(environ)
    assert KEY_ENV in str(caught.value)
    if value:
        assert value not in str(caught.value)


VECTORS = json.loads((Path(__file__).parent / "fixtures" / "tracker_vectors.json").read_text())


def test_a_body_without_ds_is_byte_identical_to_the_old_one():
    """ds left out (or not finite) changes nothing in the body."""
    old = b'{"v":1,"seq":3,"ts":10,"sent":12,"dx":1.25,"dy":-0.5,"ok":true}'
    assert write_body(3, 10, 12, 1.25, -0.5, True) == old
    assert write_body(3, 10, 12, 1.25, -0.5, True, None) == old
    assert write_body(3, 10, 12, 1.25, -0.5, True, float("nan")) == old


def test_ds_is_the_last_field_when_given():
    """A finite ds follows ok."""
    body = write_body(3, 10, 12, 1.25, -0.5, True, 1.0125)
    assert body.endswith(b'"ok":true,"ds":1.0125}')
    assert verify_datagram(sign_datagram(body, KEY), KEY, 20)["ds"] == 1.0125


@pytest.mark.parametrize("ds", [0, -1.0, True, "1.0", None])
def test_a_bad_ds_is_malformed(ds):
    """ds must be a number above 0, not a bool, string or null."""
    fields = json.loads(write_body(3, 10, 12, 1.0, 2.0, True))
    fields["ds"] = ds
    body = json.dumps(fields, separators=(",", ":")).encode("ascii")
    with pytest.raises(Refused) as caught:
        verify_datagram(sign_datagram(body, KEY), KEY, 20)
    assert caught.value.reason == "malformed"


@pytest.mark.parametrize("case", VECTORS["cases"], ids=lambda case: case["name"])
def test_the_shared_vectors(case):
    """Every shared vector is refused for its reason or accepted with its fields."""
    key = bytes(range(32))  # the test-only key the vectors are signed with
    expect = case["expect"]
    args = (case["datagram"].encode("ascii"), key, case["now_ms"])
    if "refused" in expect:
        with pytest.raises(Refused) as caught:
            verify_datagram(*args, last_seq=case["last_seq"])
        assert caught.value.reason == expect["refused"]
        return
    fields = verify_datagram(*args, last_seq=case["last_seq"])
    names = ("seq", "dx", "dy", "ds")
    assert {k: fields[k] for k in names} == {k: expect[k] for k in names}
    assert fields["ok"] is expect.get("frame_ok", True)
