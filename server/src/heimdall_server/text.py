"""Text from the network made safe to print or log."""


def printable(payload: bytes) -> str:
    """Returns bytes as text that is safe to print to a terminal: printable
    ASCII as is, and every other byte as \\xNN. Messages come from the network,
    so one must never reach the terminal as a control sequence that could
    clear or rewrite the screen. A signed reading is plain ASCII, so it prints unchanged."""
    return "".join(chr(byte) if 0x20 <= byte <= 0x7E else f"\\x{byte:02x}" for byte in payload)
