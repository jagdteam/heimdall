"""The live tracker's message to Gjallarhorn: one signed UDP datagram per video
frame. verify_datagram is the reference check Gjallarhorn copies (drift-hold
plan, step C4).

A datagram is the body, a dot, and the signature:

    {"v":1,"seq":0,"ts":..,"sent":..,"dx":..,"dy":..,"ok":true}.<signature>

The body may end with one more field, "ds" (the picture's scale since the
previous frame; absent means 1.0). The version stays 1.

The signature is the unpadded base64url of HMAC-SHA256 over the body's bytes,
keyed with HEIMDALL_TRACKER_KEY. A base64url string never holds a dot, so the
last dot splits the datagram."""

import base64
import binascii
import hashlib
import hmac
import json
import math
from collections.abc import Mapping

# The environment variable holding the shared key: unpadded base64url of at
# least MIN_KEY_BYTES random bytes.
KEY_ENV = "HEIMDALL_TRACKER_KEY"
MIN_KEY_BYTES = 32
# The message format's version, the first field of every body.
VERSION = 1
# A message older than this, counted from the frame's arrival, is refused by default.
MAX_AGE_MS = 500
# The body's fields in order, each with the type its value must have.
FIELDS: dict[str, tuple[type, ...]] = {
    "v": (int,),
    "seq": (int,),
    "ts": (int,),
    "sent": (int,),
    "dx": (int, float),
    "dy": (int, float),
    "ok": (bool,),
}
# The optional last field: the picture's scale since the previous frame.
SCALE_FIELD = "ds"


class TrackerKeyError(ValueError):
    """The key is missing or unusable. The message names the variable and
    never holds the key."""


class Refused(Exception):
    """A datagram that must not be used. reason is one of malformed, bad_mac,
    too_old, not_newer."""

    def __init__(self, reason: str) -> None:
        """Keeps the reason, which is also the exception's message."""
        super().__init__(reason)
        self.reason = reason


def load_key(environ: Mapping[str, str]) -> bytes:
    """The key from the environment: unpadded base64url of at least 32 bytes.
    Raises TrackerKeyError, without printing the key, when it is missing,
    padded, not base64url, or too short."""
    text = environ.get(KEY_ENV)
    if not text:
        raise TrackerKeyError(f"{KEY_ENV} is not set; it must be unpadded base64url of 32+ bytes")
    try:
        if text.rstrip("=") != text or not text.isascii():
            raise ValueError("padded or not ASCII")
        key = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (ValueError, binascii.Error):
        raise TrackerKeyError(f"{KEY_ENV} is not unpadded base64url") from None
    if len(key) < MIN_KEY_BYTES:
        raise TrackerKeyError(
            f"{KEY_ENV} holds {len(key)} bytes; it needs at least {MIN_KEY_BYTES}"
        )
    return key


def write_body(
    seq: int, ts_ms: int, sent_ms: int, dx: float, dy: float, ok: bool, ds: float | None = None
) -> bytes:
    """The compact JSON body: seq counts messages from 0, ts is when the frame
    arrived and sent when the message left (UTC milliseconds), dx and dy are
    the picture's shift in pixels since the previous frame, and ok is false
    (with dx and dy 0) when no shift could be read. ds is the picture's scale
    since the previous frame, above 1 meaning the drone moved toward the scene;
    it is added as the last field only when given and finite, and absent means
    1.0. The version stays 1."""
    body = {"v": VERSION, "seq": seq, "ts": ts_ms, "sent": sent_ms, "dx": dx, "dy": dy, "ok": ok}
    if ds is not None and math.isfinite(ds):
        body[SCALE_FIELD] = ds
    return json.dumps(body, separators=(",", ":")).encode("ascii")


def _mac(key: bytes, body: bytes) -> bytes:
    """The unpadded base64url of HMAC-SHA256 of body."""
    digest = hmac.new(key, body, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=")


def sign_datagram(body: bytes, key: bytes) -> bytes:
    """The body, a dot, and its signature: what is sent."""
    return body + b"." + _mac(key, body)


def _parse(body: bytes) -> dict:
    """The body's fields, or Refused("malformed") when it is not exactly the
    agreed fields in the agreed types, optionally followed by ds (a finite
    number above 0)."""
    try:
        fields = json.loads(body)
    except ValueError:
        raise Refused("malformed") from None
    if not isinstance(fields, dict):
        raise Refused("malformed")
    names = list(fields)
    if names != list(FIELDS) and names != [*FIELDS, SCALE_FIELD]:
        raise Refused("malformed")
    for name, kinds in FIELDS.items():
        value = fields[name]
        # bool is an int in Python, so it only counts where a bool is wanted.
        if type(value) not in kinds:
            raise Refused("malformed")
    if fields["v"] != VERSION:
        raise Refused("malformed")
    if SCALE_FIELD in fields:
        ds = fields[SCALE_FIELD]
        if type(ds) not in (int, float) or not math.isfinite(ds) or ds <= 0:
            raise Refused("malformed")
    else:
        fields[SCALE_FIELD] = 1.0
    return fields


def verify_datagram(
    datagram: bytes,
    key: bytes,
    now_ms: int,
    max_age_ms: int = MAX_AGE_MS,
    last_seq: int | None = None,
) -> dict:
    """Checks one received datagram and returns its body as a dict (with "ds"
    set to 1.0 when the body has none), or raises
    Refused with the first reason that applies, in this order:
      malformed: not body.signature, or the body is not the agreed fields;
      bad_mac: the signature is not the key's signature of the body;
      too_old: now_ms minus the body's ts is over max_age_ms;
      not_newer: the body's seq is not above last_seq (None accepts any)."""
    body, dot, signature = datagram.rpartition(b".")
    if not dot or not body:
        raise Refused("malformed")
    # HMAC-SHA256 is 32 bytes, which is 43 characters of unpadded base64url.
    if len(signature) != 43:
        raise Refused("malformed")
    if not hmac.compare_digest(signature, _mac(key, body)):
        raise Refused("bad_mac")
    fields = _parse(body)
    if now_ms - fields["ts"] > max_age_ms:
        raise Refused("too_old")
    if last_seq is not None and fields["seq"] <= last_seq:
        raise Refused("not_newer")
    return fields
