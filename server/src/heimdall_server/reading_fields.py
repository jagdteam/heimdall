"""A reading the server accepted, its fields by the kind docs/data-schema.md
(Reading) gives them, and the check that a value is of its field's kind,
shared by the checks on each message (checks.py) and the store (store.py)."""

import math
from dataclasses import dataclass, field

TEXT_FIELDS = ("node", "jws")
INTEGER_FIELDS = ("boot", "seq", "ts", "up_ms")
DECIMAL_FIELDS = ("p_hpa", "temp_c", "tilt_deg")
FLAG_FIELDS = ("armed", "tamper")


def wanted_kind(name: str, value: object) -> str | None:
    """What kind of value the reading field must hold, when value is not of
    it, or None when it is. Only tilt_deg may be None, for an unarmed node."""
    is_number = isinstance(value, int | float) and not isinstance(value, bool)
    if name in TEXT_FIELDS:
        return None if isinstance(value, str) else "a string"
    if name in INTEGER_FIELDS:
        return None if is_number and isinstance(value, int) else "an integer"
    if name in FLAG_FIELDS:
        return None if isinstance(value, bool) else "true or false"
    if name == "tilt_deg" and value is None:
        return None
    return None if is_number and is_finite(value) else "a finite number"


def is_finite(value: int | float) -> bool:
    """True when value is a number a float can hold exactly enough to store:
    not NaN or infinite, and not a whole number too large for a float, which
    JSON allows and math.isfinite would raise OverflowError on."""
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


@dataclass(frozen=True)
class Reading:
    """One reading the server accepted: its body's fields (docs/data-schema.md,
    Reading), ts in UTC milliseconds, and jws, the whole signed message it came
    in, so it can be checked again later. jws is left out of repr to keep log lines short."""

    node: str
    boot: int
    seq: int
    ts: int
    up_ms: int
    p_hpa: float
    temp_c: float
    tilt_deg: float | None
    armed: bool
    tamper: bool
    jws: str = field(repr=False)

    def __post_init__(self) -> None:
        """Refuses, by field name, a value the schema does not allow, so no
        reading is ever stored with a field quietly changed: InfluxDB skips a NaN
        or infinite field without a word, and a cast would turn "false" into True
        and 3.7 into 3. A whole number is a fine decimal; true and false are not numbers."""
        for name in TEXT_FIELDS + INTEGER_FIELDS + DECIMAL_FIELDS + FLAG_FIELDS:
            value = getattr(self, name)
            wanted = wanted_kind(name, value)
            if wanted:
                raise ValueError(f"{name} must be {wanted}, not {value!r}")
