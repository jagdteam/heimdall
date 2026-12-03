"""Writes contracts/v1/broken: at least one broken reading (or short sequence)
per server reject reason, each named <reason>-<what>.json and signed by a
fresh throwaway node-01 key, and that key's public half as broken/node-01.pub.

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
SEVEN_DAYS_MS = 7 * 24 * 3600 * 1000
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


def case(reason: str, what: str, about: str, message: list[str], **extra: object) -> dict:
    """One case file's contents: the reason the server must give, a short
    name for what is wrong (its file is <reason>-<what>.json), why, the topic,
    the server clock, the node's latest reset (reset_ms, or null for none), the
    messages it must accept first, and the message it drops."""
    fields = {
        "reason": reason,
        "what": what,
        "about": about,
        "topic": TOPIC,
        "now_ms": NOW_MS,
        "reset_ms": None,
        "before": [],
    }
    return fields | extra | {"message": message}


def time_cases(good: list[str]) -> list[dict]:
    """The bad_time cases: just past each edge of the time window, where 60 s
    ahead and 7 days behind the server clock are still on time."""
    return [
        case(
            "bad_time",
            "61s-ahead",
            "ts is 61 s ahead of the server clock; at most 60 s is allowed.",
            good,
            now_ms=NOW_MS - 61_000,
        ),
        case(
            "bad_time",
            "60s-and-1ms-ahead",
            "ts is 60.001 s ahead of the server clock: 1 ms past the 60 s edge.",
            good,
            now_ms=NOW_MS - 60_001,
        ),
        case(
            "bad_time",
            "7d-and-1ms-old",
            "ts is 7 days and 1 ms behind the server clock: 1 ms past the 7 day edge.",
            good,
            now_ms=NOW_MS + SEVEN_DAYS_MS + 1,
        ),
    ]


def body_cases(node: FakeNode) -> list[dict]:
    """The bad_body cases: signed bodies the server refuses."""
    renamed = dict(EXAMPLE)
    renamed["temperature_c"] = renamed.pop("temp_c")
    return [
        case(
            "bad_body",
            "renamed-field",
            "Signed, but temp_c is named temperature_c, so a required field is missing.",
            parts(node, json.dumps(renamed, separators=(",", ":")).encode("ascii")),
        ),
        case(
            "bad_body",
            "float-seq",
            'Signed, but seq is written "seq":51204.0. JSON Schema counts that as an '
            "integer; the server requires an integer field to have no decimal point.",
            parts(node, body(seq=float(EXAMPLE["seq"]))),
        ),
    ]


def cases(node: FakeNode) -> list[dict]:
    """Every broken case, in the order the server runs its checks."""
    good = parts(node, body())
    changed_body = parts(node, body(p_hpa=1019.842))[1]
    older = parts(node, body(seq=EXAMPLE["seq"] - 1))
    return [
        case(
            "unknown_id",
            "node-02-topic",
            "A good reading on node-02's topic: the server has no key for node-02.",
            good,
            topic="heimdall/v1/node/node-02/reading",
        ),
        case(
            "malformed",
            "alg-none",
            'The header is {"alg":"none"}.',
            [NONE_HEADER, good[1], good[2]],
        ),
        case(
            "bad_signature",
            "changed-body",
            "p_hpa changed from 1009.842 to 1019.842 after signing, under the original signature.",
            [good[0], changed_body, good[2]],
        ),
        *body_cases(node),
        case("duplicate", "same-reading", "The same reading twice.", good, before=[good]),
        case(
            "replay",
            "older-seq",
            "seq 51203 after seq 51204 of the same boot.",
            older,
            before=[good],
        ),
        case(
            "replay",
            "before-reset",
            "ts is 1 ms before the node's latest reset (node_reset), so it was taken before it.",
            good,
            reset_ms=NOW_MS + 1,
        ),
        *time_cases(good),
    ]


def main() -> None:
    """Replaces every case file and the key in contracts/v1/broken."""
    node = FakeNode()
    BROKEN.mkdir(parents=True, exist_ok=True)
    for old in BROKEN.glob("*.json"):
        old.unlink()
    for each in cases(node):
        text = json.dumps(each, indent=2) + "\n"
        (BROKEN / f"{each['reason']}-{each['what']}.json").write_text(text)
    (BROKEN / "node-01.pub").write_bytes(node.public_key_pem())


if __name__ == "__main__":
    main()
