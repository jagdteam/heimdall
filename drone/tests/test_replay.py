"""Tests for the replay tool: a recording's H.264 sent to a local port the way
Gjallarhorn's relay sends it, so the vision code can run with no drone."""

import socket
import threading
import time
from pathlib import Path

import pytest

from heimdall_drone.drift.replay import main
from heimdall_drone.relay import RelayReader
from tests.samples import frame_index, write_mp4

FRAMES = 30


def free_port() -> int:
    """A UDP port on this machine that nothing is using right now."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_a_replayed_recording_comes_out_of_the_relay_reader_at_its_frame_rate(tmp_path: Path):
    """Every frame arrives, in order, about 1/30 s apart."""
    video = write_mp4(tmp_path / "flight.mp4", FRAMES)
    port = free_port()
    with RelayReader(port) as reader:
        sender = threading.Thread(target=main, args=([str(video), "--port", str(port)],))
        sender.start()
        frames = list(reader.frames(idle_s=1.0, first_wait_s=10.0))
        sender.join()
    assert [frame_index(f.video.to_ndarray(format="gray").mean()) for f in frames] == list(
        range(FRAMES)
    )
    span = frames[-1].time_s - frames[0].time_s
    assert span == pytest.approx((FRAMES - 1) / 30, abs=0.15)


def test_seconds_stops_the_replay_early(tmp_path: Path):
    """--seconds sends only that much of the recording."""
    video = write_mp4(tmp_path / "flight.mp4", FRAMES)
    port = free_port()
    with RelayReader(port) as reader:
        started = time.monotonic()
        sender = threading.Thread(
            target=main, args=([str(video), "--port", str(port), "--seconds", "0.5"],)
        )
        sender.start()
        frames = list(reader.frames(idle_s=1.0, first_wait_s=10.0))
        sender.join()
    assert 10 <= len(frames) <= 17
    assert time.monotonic() - started < 3


@pytest.mark.parametrize("port", ["11111", "8890"])
def test_the_tellos_own_ports_are_refused(tmp_path: Path, port: str):
    """Only Gjallarhorn talks to the Tello, so the replay never sends to its ports."""
    video = write_mp4(tmp_path / "flight.mp4", 3)
    assert main([str(video), "--port", port]) == 2
