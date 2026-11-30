"""Tests that contracts/v1 says what docs/data-schema.md says (decision 0005
in the team brain): every message in the doc has a schema, each schema has the
doc's field names, types, and required fields, each example body in the doc
matches its schema, and the test vector files are the doc's own, byte for byte.

The doc wins a disagreement, so when one of these fails after a doc change,
the fix goes in contracts/v1. A pull request that changes a message in one
and not the other, or adds a message to the doc with no schema, fails here."""

import json
import re

import pytest

from tests.contract_helpers import CONTRACTS, DATA_SCHEMA_DOC, SCHEMA_FILES, VECTORS, validator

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

# A Markdown heading line: its level (its run of #) and its title.
HEADING = re.compile(r"^(#+) (.+)$", re.MULTILINE)


def section(title: str) -> str:
    """The text of the doc's section with this heading title, at any heading
    level, up to the next heading of the same or a higher level."""
    text = DATA_SCHEMA_DOC.read_text()
    headings = list(HEADING.finditer(text))
    matches = [each for each in headings if each.group(2) == title]
    assert matches, f"docs/data-schema.md has no heading {title!r}"
    start, level = matches[0].start(), len(matches[0].group(1))
    later = [each for each in headings if each.start() > start]
    ends = [each.start() for each in later if len(each.group(1)) <= level]
    return text[start : ends[0] if ends else len(text)]


def doc_messages() -> dict[str, str]:
    """Every message in the doc's "Messages at a glance" table, by the name the
    tests use for it (its name in lower case, spaces as _), with the heading of
    its section: the name, then the table's sender and receiver, such as
    "Reading (node to server)". A message added to the table shows up here."""
    messages = {}
    for line in section("Messages at a glance").splitlines():
        cells = [cell.strip() for cell in line.split("|")[1:-1]]
        if len(cells) < 3 or cells[0] in ("Message", "---"):
            continue
        name, sender_to_receiver = cells[0], cells[2].split(",")[0]
        messages[name.lower().replace(" ", "_")] = f"{name} ({sender_to_receiver})"
    return messages


# Each message's section heading in the doc, by the name the tests use for it,
# read from the doc's table when the tests are collected.
SECTIONS = doc_messages()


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


def test_the_table_lists_at_least_the_five_v1_messages():
    """The table still parses into the reading, ack, drone state, node state,
    and drone altitude, so a table the parser no longer reads cannot leave the
    tests below with nothing to check."""
    assert {"reading", "ack", "drone_state", "node_state", "drone_altitude"} <= set(SECTIONS)


@pytest.mark.parametrize("message", SECTIONS)
def test_each_message_in_the_doc_has_a_schema(message):
    """Every message in the doc's table has a schema file in contracts/v1, so a
    message added to the doc with no schema fails here."""
    assert message in SCHEMA_FILES, f"contracts/v1 has no schema for {SECTIONS[message]}"
    assert (CONTRACTS / "schemas" / SCHEMA_FILES[message]).is_file()


def test_each_schema_is_for_a_message_in_the_doc():
    """Every schema is for a message in the doc's table, so a message taken out
    of the doc cannot leave its schema behind."""
    assert set(SCHEMA_FILES) <= set(SECTIONS)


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


@pytest.mark.parametrize("message", ["ack", "node_state"])
def test_each_state_schemas_states_are_the_docs_node_states(message):
    """The ack's and the node state's state is one of the doc's node states
    (Node state (server)), in the doc's order."""
    states = re.findall(r"^\d\. `([a-z]+)`", section("Node state (server)"), re.MULTILINE)
    assert validator(message).schema["properties"]["state"]["enum"] == states


@pytest.mark.parametrize(("body_of", "schema_of"), [("ack", "node_state"), ("node_state", "ack")])
def test_an_ack_and_a_node_state_cannot_pass_as_each_other(body_of, schema_of):
    """Both are signed with the server's key and carry no type field, so only
    their required fields tell them apart (Server to drone laptop): the doc's
    example of each is invalid against the other's schema."""
    assert not validator(schema_of).is_valid(example_body(body_of))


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
