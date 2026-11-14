"""Tests for RelayReader: frames sent to a local UDP port the way Gjallarhorn's
relay sends them come out whole, with the time each was received."""

import socket
import threading
import time

import pytest

from heimdall_drone.relay import RelayReader
from tests.samples import datagrams, frame_index, h264_stream


def free_port() -> int:
    """A UDP port on this machine that nothing is using right now."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def send_later(port: int, pieces: list[bytes], delay_s: float = 0.0) -> threading.Thread:
    """Starts sending pieces to port, 1 ms apart, from another thread after
    delay_s, as the relay would."""

    def send() -> None:
        """Waits delay_s, sends every piece, then stops."""
        time.sleep(delay_s)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            for piece in pieces:
                sender.sendto(piece, ("127.0.0.1", port))
                time.sleep(0.001)

    sender = threading.Thread(target=send)
    sender.start()
    return sender


@pytest.mark.parametrize("port", [11111, 8890])
def test_the_tellos_own_ports_are_refused(port):
    """Only Gjallarhorn opens the Tello's ports, so the reader refuses them."""
    with pytest.raises(ValueError, match="Gjallarhorn"):
        RelayReader(port)


@pytest.mark.parametrize("port", [0, 80, 1023, 65536])
def test_a_port_outside_1024_to_65535_is_refused(port):
    """A port that needs root, or does not exist, is refused."""
    with pytest.raises(ValueError, match="1024"):
        RelayReader(port)


def test_it_listens_on_this_machine_only():
    """The relay and the vision code share a laptop, so the port is 127.0.0.1 only."""
    port = free_port()
    with RelayReader(port) as reader:
        assert reader.address == ("127.0.0.1", port)


def test_frames_sent_to_the_port_come_out_whole_with_their_times():
    """Frames sent as datagrams come out in order, timed between the first
    send and the end, and every datagram is counted."""
    port = free_port()
    with RelayReader(port) as reader:
        started = time.time()
        sender = send_later(port, datagrams(h264_stream(30)))
        frames = list(reader.frames(idle_s=0.5))
        sender.join()
    assert [frame_index(frame.bgr().mean()) for frame in frames] == list(range(30))
    times = [frame.time_s for frame in frames]
    assert times == sorted(times)
    assert started <= times[0] and times[-1] <= time.time()
    assert reader.datagrams == len(datagrams(h264_stream(30)))


def test_a_slow_reader_still_gets_each_frames_arrival_time():
    """A frame's time is when it arrived, not when a slow consumer got to it:
    30 frames sent in about 0.1 s and read 20 ms apart keep their send times."""
    port = free_port()
    with RelayReader(port) as reader:
        sender = send_later(port, datagrams(h264_stream(30)))
        frames = []
        for frame in reader.frames(idle_s=0.5):
            frames.append(frame)
            time.sleep(0.02)
        sender.join()
    assert len(frames) == 30
    # Read one by one, the 30 frames took over 0.6 s; they arrived far faster.
    assert frames[-1].time_s - frames[0].time_s < 0.3


def test_a_relay_starting_later_than_the_idle_time_is_still_read():
    """The reader can be started first: it waits for the relay, then times out on idle."""
    port = free_port()
    with RelayReader(port) as reader:
        sender = send_later(port, datagrams(h264_stream(5)), delay_s=0.4)
        frames = list(reader.frames(idle_s=0.2, first_wait_s=5.0))
        sender.join()
    assert len(frames) == 5


def test_nothing_sent_ends_after_the_first_wait_with_no_frames():
    """With no relay at all, reading ends after first_wait_s with no frames."""
    with RelayReader(free_port()) as reader:
        started = time.monotonic()
        assert list(reader.frames(idle_s=5.0, first_wait_s=0.2)) == []
    assert 0.2 <= time.monotonic() - started < 1.0


def test_a_reader_reads_one_stream_only():
    """Once a stream has ended, the decoder is spent, so reading again is refused."""
    with RelayReader(free_port()) as reader:
        assert list(reader.frames(idle_s=0.1, first_wait_s=0.1)) == []
        with pytest.raises(RuntimeError, match="one stream"):
            list(reader.frames(idle_s=0.1, first_wait_s=0.1))
