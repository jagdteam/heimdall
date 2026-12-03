"""Shared reading of contracts/v1 for the contract tests: where its files are,
its JSON Schemas as validators, and its signed messages, which are stored as
three parts (header, body, signature) and joined with dots here, as
docs/data-schema.md (Test vector) prints them. Secret scanners read a whole
compact message as a login token, so no file holds one joined."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator

# The repo's root, and in it the machine-checked copy of docs/data-schema.md.
REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = REPO_ROOT / "contracts" / "v1"
DATA_SCHEMA_DOC = REPO_ROOT / "docs" / "data-schema.md"

# The doc's test vectors with their throwaway public keys, and at least one
# broken reading (or short sequence) per server reject reason with the key that signed them.
VECTORS = CONTRACTS / "vectors"
BROKEN = CONTRACTS / "broken"

# Each message body's schema file, by the name the tests use for the message.
SCHEMA_FILES = {
    "reading": "reading.schema.json",
    "ack": "ack.schema.json",
    "drone_state": "drone-state.schema.json",
    "node_state": "node-state.schema.json",
    "drone_altitude": "drone-altitude.schema.json",
}


def validator(message: str) -> Draft202012Validator:
    """A draft 2020-12 validator for one message body's schema, after
    checking that the schema itself is a valid draft 2020-12 schema."""
    schema = json.loads((CONTRACTS / "schemas" / SCHEMA_FILES[message]).read_text())
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def join(parts: list[str]) -> str:
    """Joins a message's stored parts into the compact JWS the server receives."""
    return ".".join(parts)


def vector_message(name: str) -> str:
    """One of the doc's signed test vectors, such as reading or ack, as a
    compact JWS. The file holds its three parts, one per line."""
    return join((VECTORS / f"{name}.txt").read_text().splitlines())


def broken_cases() -> list[Path]:
    """Every broken case file, at least one per reject reason, sorted by name."""
    return sorted(BROKEN.glob("*.json"))


def case_reason(case_file: Path) -> str:
    """The reject reason a broken case file is named after: the part of its
    name before the first -, such as bad_time in bad_time-61s-ahead.json."""
    return case_file.stem.split("-", 1)[0]
