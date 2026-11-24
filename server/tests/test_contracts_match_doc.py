"""Tests that contracts/v1 says what docs/data-schema.md says (decision 0005
in the team brain): each schema has the doc's field names, types, and required
fields, each example body in the doc matches its schema, and the test vector
files are the doc's own, byte for byte.

The doc wins a disagreement, so when one of these fails after a doc change,
the fix goes in contracts/v1. A pull request that changes a message in one
and not the other fails here."""

import json
import re

import pytest

from tests.contract_helpers import DATA_SCHEMA_DOC, VECTORS, validator

# Each message's section heading in the doc, by the name the tests use for it.
SECTIONS = {
    "reading": "Reading (node to server)",
    "ack": "Ack (server to node)",
    "drone_state": "Drone state (drone laptop to server)",
}

# The doc's type words and the JSON Schema type each one means.
DOC_TYPES = {
    "int": "integer",
    "number": "number",
    "string": "string",
    "bool": "boolean",
    "number or null": ["number", "null"],
}

# A fenced code block's text.
CODE_BLOCK = re.compile(r"^```\n(.*?)\n```$", re.MULTILINE | re.DOTALL)


def section(title: str) -> str:
    """The text of one ## section of the doc, up to the next ## heading."""
    text = DATA_SCHEMA_DOC.read_text()
    start = text.index(f"\n## {title}\n")
    end = text.find("\n## ", start + 1)
    return text[start : end if end != -1 else len(text)]


def table_fields(title: str) -> dict[str, str]:
    """The field table of one message's section: each field name and its doc
    type word. A row that names several fields gives each of them its type."""
    fields = {}
    for line in section(title).splitlines():
        if not line.startswith("| `"):
            continue
        names_cell, type_cell = line.split("|")[1:3]
        for name in re.findall(r"`([^`]+)`", names_cell):
            fields[name] = type_cell.strip()
    return fields


def doc_schema_types(message: str) -> dict[str, object]:
    """Each field of a message and the JSON Schema type the doc gives it. The
    ack's node, boot, and seq have no type of their own in the doc: they are
    copied from the reading, so they take the reading's types."""
    reading = table_fields(SECTIONS["reading"])
    fields = table_fields(SECTIONS[message])
    return {name: DOC_TYPES[kind or reading[name]] for name, kind in fields.items()}


def example_body(message: str) -> dict:
    """The doc's example body for a message: the first code block in its section."""
    return json.loads(CODE_BLOCK.findall(section(SECTIONS[message]))[0])


@pytest.mark.parametrize("message", SECTIONS)
def test_each_schema_has_the_docs_fields_and_types(message):
    """The schema's properties and their types are exactly the doc table's rows."""
    schema = validator(message).schema
    types = {name: spec["type"] for name, spec in schema["properties"].items()}
    assert types == doc_schema_types(message)


@pytest.mark.parametrize("message", SECTIONS)
def test_each_schema_requires_every_field_the_doc_lists(message):
    """Every field in the doc's table is required, in the table's order: v1
    has no optional field."""
    assert validator(message).schema["required"] == list(doc_schema_types(message))


@pytest.mark.parametrize("message", SECTIONS)
def test_each_doc_example_body_matches_its_schema(message):
    """The doc's example body for each message is valid against its schema."""
    validator(message).validate(example_body(message))


def test_the_ack_schemas_states_are_the_docs_node_states():
    """The ack's state is one of the doc's node states (Node state), in the doc's order."""
    states = re.findall(r"^\d\. `([a-z]+)`", section("Node state (server)"), re.MULTILINE)
    assert validator("ack").schema["properties"]["state"]["enum"] == states


def test_the_vector_files_are_the_docs_test_vector():
    """The two signed messages and their public keys in contracts/v1/vectors
    are exactly the doc's Test vector, in the doc's order: node key, raw node
    key, reading, server key, ack."""
    blocks = CODE_BLOCK.findall(section("Test vector"))
    node_key, _raw_node_key, reading, server_key, ack = blocks
    assert (VECTORS / "node-01.pub").read_text() == node_key + "\n"
    assert (VECTORS / "reading.txt").read_text() == reading + "\n"
    assert (VECTORS / "server.pub").read_text() == server_key + "\n"
    assert (VECTORS / "ack.txt").read_text() == ack + "\n"
