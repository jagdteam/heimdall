"""Tests for the video tee: every datagram from Gjallarhorn's relay is passed on
unchanged to each listener, so SLAM and the beacon finder share one relay."""

import os
import socket
import subprocess
import sys
import threading

import pytest

from heimdall_drone.beacon.tee import Tee, parse_args
from tests.test_relay import free_port


def listener() -> socket.socket:
    """A UDP socket on a free local port, waiting up to 2 s per datagram."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    sock.settimeout(2.0)
    return sock


def start(tee: Tee) -> threading.Thread:
    """Runs the tee on a thread of its own until it is closed."""
    thread = threading.Thread(target=tee.run, daemon=True)
    thread.start()
    return thread


def send(port: int, pieces: list[bytes]) -> None:
    """Sends each piece to port on this machine, as the relay does."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        for piece in pieces:
            sender.sendto(piece, ("127.0.0.1", port))


def test_every_datagram_reaches_every_listener_unchanged_and_in_order():
    """Two listeners each get the same bytes, in the order they were sent."""
    first, second = listener(), listener()
    pieces = [bytes([n]) * size for n, size in enumerate([1, 1460, 7, 1460, 300])]
    tee = Tee(free_port(), [first.getsockname()[1], second.getsockname()[1]])
    thread = start(tee)
    send(tee.address[1], pieces)
    try:
        for sock in (first, second):
            assert [sock.recv(65535) for _ in pieces] == pieces
    finally:
        tee.close()
        thread.join(timeout=2)
        first.close()
        second.close()
    assert tee.forwarded == len(pieces)


def test_a_listener_that_is_not_running_does_not_stop_the_other():
    """SLAM not started yet: the finder still gets every datagram."""
    alive = listener()
    tee = Tee(free_port(), [free_port(), alive.getsockname()[1]])
    thread = start(tee)
    pieces = [b"a" * 100, b"b" * 200, b"c" * 300]
    try:
        for piece in pieces:
            send(tee.address[1], [piece])
            assert alive.recv(65535) == piece
    finally:
        tee.close()
        thread.join(timeout=2)
        alive.close()


@pytest.mark.parametrize(
    ("listen", "outs"), [(11111, [11116]), (11112, [8890]), (11112, [11112, 11116])]
)
def test_the_tellos_ports_and_a_loop_back_to_itself_are_refused(listen, outs):
    """It never opens or sends to the Tello's own ports, nor forwards to its own port."""
    with pytest.raises(ValueError, match="port"):
        Tee(listen, outs)


def test_the_default_ports_are_the_relay_slam_and_the_finder():
    """It listens on 11112 and forwards to 11116 (SLAM) and 11117 (the finder)."""
    args = parse_args([])
    assert (args.listen_port, args.slam_port, args.finder_port) == (11112, 11116, 11117)


def test_the_command_refuses_a_tello_port_with_exit_2():
    """Started with the Tello's video port, it exits 2 saying why."""
    result = subprocess.run(
        [sys.executable, "-m", "heimdall_drone.beacon.tee", "--slam-port", "11111"],
        env=dict(os.environ),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 2
    assert "port" in result.stderr
