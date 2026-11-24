"""Writes contracts/v1/broken: one broken reading (or short sequence) per
server reject reason, each signed by a fresh throwaway node-01 key, and that
key's public half as broken/node-01.pub.

The private key lives only in memory while this runs and is never written,
so no file in the repo can sign a new message; to change a case, change it
here and run this again from server/, which replaces every case and the key:

    .venv/bin/python -m tests.make_broken_contracts

Every case starts from the doc's example reading (docs/data-schema.md,
Reading), so each breaks exactly one rule.
"""

import base64
import json

from tests.contract_helpers import BROKEN
from tests.fake_node import FakeNode

# The doc's example reading body, and its ts, used as the server clock.
EXAMPLE = {
    "v": 1,
    "node": "node-01",
    "boot": 3,
    "seq": 51204,
    "ts": 1794212345678,
    "up_ms": 9015000,
    "p_hpa": 1009.842,
    "temp_c": 21.63,
    "tilt_deg": 0.2,
    "armed": True,
    "tamper": False,
}
NOW_MS = EXAMPLE["ts"]
TOPIC = "heimdall/v1/node/node-01/reading"

# base64url of {"alg":"none"}: an unsigned JWS's header, which the server must refuse.
NONE_HEADER = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()


def body(**changes: object) -> bytes:
    """The example body with the given fields changed, as compact JSON."""
    return json.dumps(EXAMPLE | changes, separators=(",", ":")).encode("ascii")


def parts(node: FakeNode, raw: bytes) -> list[str]:
    """Signs a body as the node and returns the message's three parts, kept
    apart so no file holds a whole compact JWS (see contract_helpers.py)."""
    return node.sign(raw).split(".")


def case(reason: str, about: str, message: list[str], **extra: object) -> dict:
    """One case file's contents: the reason the server must give, why, the
    topic, the server clock, the messages it must accept first, and the message it drops."""
    fields = {"reason": reason, "about": about, "topic": TOPIC, "now_ms": NOW_MS, "before": []}
    return fields | extra | {"message": message}


def cases(node: FakeNode) -> list[dict]:
    """Every broken case, in the order the server runs its checks."""
    good = parts(node, body())
    renamed = dict(EXAMPLE)
    renamed["temperature_c"] = renamed.pop("temp_c")
    changed_body = parts(node, body(p_hpa=1019.842))[1]
    older = parts(node, body(seq=EXAMPLE["seq"] - 1))
    return [
        case(
            "unknown_id",
            "A good reading on node-02's topic: the server has no key for node-02.",
            good,
            topic="heimdall/v1/node/node-02/reading",
        ),
        case("malformed", 'The header is {"alg":"none"}.', [NONE_HEADER, good[1], good[2]]),
        case(
            "bad_signature",
            "p_hpa changed from 1009.842 to 1019.842 after signing, under the original signature.",
            [good[0], changed_body, good[2]],
        ),
        case(
            "bad_body",
            "Signed, but temp_c is named temperature_c, so a required field is missing.",
            parts(node, json.dumps(renamed, separators=(",", ":")).encode("ascii")),
        ),
        case("duplicate", "The same reading twice.", good, before=[good]),
        case("replay", "seq 51203 after seq 51204 of the same boot.", older, before=[good]),
        case(
            "bad_time",
            "ts is 61 s ahead of the server clock; at most 60 s is allowed.",
            good,
            now_ms=NOW_MS - 61_000,
        ),
    ]


def main() -> None:
    """Replaces every case file and the key in contracts/v1/broken."""
    node = FakeNode()
    BROKEN.mkdir(parents=True, exist_ok=True)
    for old in BROKEN.glob("*.json"):
        old.unlink()
    for each in cases(node):
        text = json.dumps(each, indent=2) + "\n"
        (BROKEN / f"{each['reason']}.json").write_text(text)
    (BROKEN / "node-01.pub").write_bytes(node.public_key_pem())


if __name__ == "__main__":
    main()
