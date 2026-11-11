"""Tests for printable(): the server prints messages from the network to a
terminal, so anything but plain printable ASCII is shown escaped, never sent
to the terminal as is (an escape sequence could clear or rewrite the screen)."""

from heimdall_server.subscriber import printable
from tests.fake_node import FakeNode


def test_a_signed_reading_prints_unchanged():
    """A signed reading is plain ASCII, so it prints exactly as received."""
    message = FakeNode().next_reading()
    assert printable(message.encode("ascii")) == message


def test_terminal_control_characters_are_escaped():
    """Escape codes, newlines and bells print as \\xNN, so a message cannot drive the terminal."""
    assert printable(b"a\x1b[2Jb\nc\x07") == "a\\x1b[2Jb\\x0ac\\x07"


def test_bytes_outside_ascii_are_escaped():
    """Bytes above printable ASCII, such as UTF-8 letters and DEL, print as \\xNN too."""
    assert printable("é".encode()) == "\\xc3\\xa9"
    assert printable(b"\x7f\xff") == "\\x7f\\xff"
