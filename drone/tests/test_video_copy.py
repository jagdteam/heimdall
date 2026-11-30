"""Tests for VideoCopy: every datagram Gjallarhorn relays to one port reaches
each copy port unchanged and in order, so two readers can share one relay."""

import socket
import threading
import time

import pytest

from heimdall_drone import video_copy
from heimdall_drone.video_copy import VideoCopy, main
from tests.test_relay import free_port


def receiver(port: int) -> socket.socket:
    """A UDP socket bound to port on this machine, waiting at most 2 s per read."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", port))
    sock.settimeout(2.0)
    return sock


def send(port: int, pieces: list[bytes]) -> None:
    """Sends each piece to port, 1 ms apart, as the relay would."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        for piece in pieces:
            sender.sendto(piece, ("127.0.0.1", port))
            time.sleep(0.001)


def test_every_datagram_reaches_each_copy_unchanged_and_in_order():
    """Two readers each get the whole stream, byte for byte."""
    listen, first, second = free_port(), free_port(), free_port()
    pieces = [bytes([n]) * (100 + n) for n in range(50)]
    with receiver(first) as one, receiver(second) as two, VideoCopy(listen, [first, second]):
        send(listen, pieces)
        assert [one.recv(65535) for _ in pieces] == pieces
        assert [two.recv(65535) for _ in pieces] == pieces


def test_a_copy_port_with_no_reader_does_not_stop_the_others():
    """Nothing listening on one copy port is fine; the other still gets everything."""
    listen, idle, live = free_port(), free_port(), free_port()
    pieces = [b"\x00\x00\x00\x01" + bytes([n]) for n in range(20)]
    with receiver(live) as reader, VideoCopy(listen, [idle, live]) as copy:
        send(listen, pieces)
        assert [reader.recv(65535) for _ in pieces] == pieces
        time.sleep(0.1)
        assert copy.received == len(pieces)


@pytest.mark.parametrize("port", [11111, 8890])
def test_the_tellos_own_ports_are_refused_to_listen_on(port):
    """Only Gjallarhorn opens the Tello's ports."""
    with pytest.raises(ValueError, match="Tello's own"):
        VideoCopy(port, [free_port()])


@pytest.mark.parametrize("port", [11111, 8890])
def test_the_tellos_own_ports_are_refused_as_copies(port):
    """Sending into the Tello's ports could confuse Gjallarhorn, so they are refused too."""
    with pytest.raises(ValueError, match="Tello's own"):
        VideoCopy(free_port(), [port])


def test_copying_to_the_port_it_listens_on_is_refused():
    """That would feed every datagram back to itself forever."""
    port = free_port()
    with pytest.raises(ValueError, match="listens on"):
        VideoCopy(port, [port])


def test_at_least_one_copy_port_is_needed():
    """A copy with nowhere to send is a mistake, not a quiet no-op."""
    with pytest.raises(ValueError, match="at least one"):
        VideoCopy(free_port(), [])


def test_the_command_line_copies_until_stopped():
    """python -m heimdall_drone.video_copy --listen L --to A runs until stopped."""
    listen, target = free_port(), free_port()
    stop = threading.Event()
    runner = threading.Thread(
        target=main, args=(["--listen", str(listen), "--to", str(target)], stop)
    )
    with receiver(target) as reader:
        runner.start()
        time.sleep(0.2)
        send(listen, [b"frame"])
        assert reader.recv(65535) == b"frame"
        stop.set()
        runner.join(timeout=2)
    assert not runner.is_alive()


def test_the_command_line_refuses_a_tello_port():
    """A bad port exits 2 with a message, before anything opens."""
    assert main(["--listen", "11111", "--to", str(free_port())]) == 2


def test_a_port_unreachable_report_does_not_stop_the_copy(monkeypatch):
    """Windows raises ConnectionResetError on recv after a copy found no reader;
    the copy keeps going."""
    real_socket = socket.socket
    made = []

    def make_socket(*args, **kwargs):
        """The first socket made (the listening one) fails its first recv."""
        sock = real_socket(*args, **kwargs)
        made.append(sock)
        return _ResetOnce(sock) if len(made) == 1 else sock

    listen, target = free_port(), free_port()
    with receiver(target) as reader:
        # Patched only now, so the first socket made is the copy's listening one.
        monkeypatch.setattr(video_copy.socket, "socket", make_socket)
        with VideoCopy(listen, [target]) as copy:
            monkeypatch.undo()
            send(listen, [b"after"])
            assert reader.recv(65535) == b"after"
            assert copy._in.resets == 1


class _ResetOnce:
    """A socket whose first recv fails the way Windows reports an unreachable
    port; everything else goes to the real socket."""

    def __init__(self, real):
        """Keeps the real socket."""
        self._real = real
        self.resets = 0

    def recv(self, size):
        """Raises ConnectionResetError once, then reads normally."""
        if self.resets == 0:
            self.resets += 1
            raise ConnectionResetError(10054, "port unreachable")
        return self._real.recv(size)

    def __getattr__(self, name):
        """Passes every other attribute to the real socket."""
        return getattr(self._real, name)
