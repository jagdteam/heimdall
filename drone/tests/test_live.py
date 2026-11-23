"""Tests for the live tracker: frames in, signed shift datagrams out."""

import os
import subprocess
import sys
import threading

import av
import cv2
import numpy as np
import pytest

from heimdall_drone.drift.live import LiveTracker, NewestFrame, Recorder, parse_args
from heimdall_drone.drift.tracker_message import (
    KEY_ENV,
    sign_datagram,
    verify_datagram,
    write_body,
)
from heimdall_drone.frames import Frame
from tests.test_picture_shift import moved, texture

KEY = bytes(range(32))
# The Tello's frame size; the tracker measures it at half size.
WIDTH, HEIGHT = 960, 720
START_S = 1_800_000_000.0


def frame_of(index: int, picture: np.ndarray, time_s: float) -> Frame:
    """A frame holding the grayscale picture."""
    return Frame(index, time_s, av.VideoFrame.from_ndarray(picture, format="gray"))


def test_a_known_shift_comes_out_in_full_frame_pixels():
    """A scene slid 6 px right and 4 px down per frame at full size is
    reported as that, though only the half-size picture is measured."""
    scene = texture(WIDTH, HEIGHT)
    now = [START_S]
    tracker = LiveTracker(KEY, clock=lambda: now[0])
    messages = []
    for index in range(4):
        picture = moved(scene, 6.0 * index, 4.0 * index)
        arrival = START_S + index / 30
        now[0] = arrival + 0.02
        data = tracker.datagram_for(frame_of(index, picture, arrival))
        messages.append(verify_datagram(data, KEY, int(now[0] * 1000)))
    assert [m["seq"] for m in messages] == [0, 1, 2, 3]
    assert messages[0]["ok"] is False
    assert (messages[0]["dx"], messages[0]["dy"]) == (0.0, 0.0)
    for message in messages[1:]:
        assert message["ok"] is True
        assert message["dx"] == pytest.approx(6.0, abs=0.5)
        assert message["dy"] == pytest.approx(4.0, abs=0.5)
    assert messages[2]["ts"] == round((START_S + 2 / 30) * 1000)
    assert messages[2]["sent"] == round((START_S + 2 / 30 + 0.02) * 1000)


def test_a_blank_frame_is_sent_as_not_ok():
    """When no shift can be read, ok is false and dx, dy are 0."""
    tracker = LiveTracker(KEY, clock=lambda: START_S)
    tracker.datagram_for(frame_of(0, texture(WIDTH, HEIGHT), START_S))
    blank = np.full((HEIGHT, WIDTH), 128, np.uint8)
    data = tracker.datagram_for(frame_of(1, blank, START_S + 0.03))
    message = verify_datagram(data, KEY, round(START_S * 1000))
    assert message["ok"] is False
    assert (message["dx"], message["dy"]) == (0.0, 0.0)


def run_module(args: list[str], environ: dict[str, str]) -> subprocess.CompletedProcess:
    """Runs the live tracker as a command with the given key setting and no other key."""
    env = {k: v for k, v in os.environ.items() if k != KEY_ENV} | environ
    return subprocess.run(
        [sys.executable, "-m", "heimdall_drone.drift.live", *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_it_refuses_to_start_without_a_key():
    """No key in the environment: exit 2 naming the variable."""
    result = run_module([], {})
    assert result.returncode == 2
    assert KEY_ENV in result.stderr


def test_it_refuses_a_short_key_and_never_prints_it():
    """A 30-byte key is refused and not echoed."""
    short = "A" * 40
    result = run_module([], {KEY_ENV: short})
    assert result.returncode == 2
    assert short not in result.stderr + result.stdout


@pytest.mark.parametrize(
    "args", [["--relay-port", "11111"], ["--gj-port", "8890"], ["--gj-port", "11112"]]
)
def test_it_refuses_the_tellos_ports_and_a_shared_port(args):
    """It never opens or sends to 8890 or 11111, and the relay and
    Gjallarhorn ports differ."""
    result = run_module(args, {KEY_ENV: "A" * 43})
    assert result.returncode == 2
    assert "port" in result.stderr


def test_only_the_newest_waiting_frame_is_kept_and_the_skipped_are_counted():
    """When frames pile up before the tracker takes one, it gets the newest and
    the rest are counted as skipped."""
    slot = NewestFrame()
    scene = texture(WIDTH, HEIGHT)
    for index in range(5):
        slot.put(frame_of(index, scene, START_S + index / 30))
    assert slot.get().index == 4
    assert slot.skipped == 4
    slot.put(frame_of(5, scene, START_S + 5 / 30))
    assert slot.get().index == 5
    assert slot.skipped == 4
    slot.close()
    assert slot.get() is None


def test_a_taken_slot_waits_for_the_next_frame():
    """get() blocks until a frame is put, and a closed empty slot gives None."""
    slot = NewestFrame()
    scene = texture(WIDTH, HEIGHT)
    threading.Timer(0.1, lambda: slot.put(frame_of(0, scene, START_S))).start()
    assert slot.get().index == 0


def test_the_shift_across_skipped_frames_is_the_sum_across_the_gap():
    """Frames 1 to 3 are skipped: the message for frame 4 carries the whole
    4 frames' slide (24 px right, 16 px down), so no movement is lost."""
    scene = texture(WIDTH, HEIGHT)
    tracker = LiveTracker(KEY, clock=lambda: START_S)
    tracker.datagram_for(frame_of(0, scene, START_S))
    slot = NewestFrame()
    for index in range(1, 5):
        slot.put(frame_of(index, moved(scene, 6.0 * index, 4.0 * index), START_S + index / 30))
    newest = slot.get()
    message = verify_datagram(tracker.datagram_for(newest), KEY, round(START_S * 1000))
    assert message["seq"] == 1
    assert message["ts"] == round((START_S + 4 / 30) * 1000)
    assert message["dx"] == pytest.approx(24.0, abs=1.0)
    assert message["dy"] == pytest.approx(16.0, abs=1.0)


def sent_messages(count: int) -> list[bytes]:
    """Datagrams for a slid scene with a blank third frame (it and the next read ok false)."""
    scene = texture(WIDTH, HEIGHT)
    tracker = LiveTracker(KEY, clock=lambda: START_S + 0.02)
    pictures = [moved(scene, 6.0 * i, 4.0 * i) for i in range(count)]
    if count > 2:
        pictures[2] = np.full((HEIGHT, WIDTH), 128, np.uint8)
    return [tracker.datagram_for(frame_of(i, p, START_S + i / 30)) for i, p in enumerate(pictures)]


def test_the_record_has_a_header_and_one_row_per_message_matching_its_body(tmp_path):
    """Each row carries the sent message's seq, ts, sent, dx, dy and ok."""
    path = tmp_path / "live.csv"
    recorder = Recorder(path)
    datagrams = sent_messages(4)
    for data in datagrams:
        recorder.write(data)
    recorder.close()
    lines = path.read_text().splitlines()
    assert lines[0] == "seq,ts,sent,dx,dy,ok,ds"
    assert len(lines) == 5
    for line, data in zip(lines[1:], datagrams, strict=True):
        body = verify_datagram(data, KEY, round(START_S * 1000))
        seq, ts, sent, dx, dy, ok, _ds = line.split(",")
        assert (int(seq), int(ts), int(sent)) == (body["seq"], body["ts"], body["sent"])
        assert (float(dx), float(dy)) == (body["dx"], body["dy"])
        assert ok == ("true" if body["ok"] else "false")
    assert [line.split(",")[0] for line in lines[1:]] == ["0", "1", "2", "3"]
    assert [line.split(",")[5] for line in lines[1:]] == ["false", "true", "false", "false"]


def test_a_row_can_be_read_before_the_file_is_closed(tmp_path):
    """Every row is flushed, so a crash keeps what was written."""
    path = tmp_path / "live.csv"
    recorder = Recorder(path)
    assert path.read_text() == "seq,ts,sent,dx,dy,ok,ds\n"
    recorder.write(sent_messages(1)[0])
    assert len(path.read_text().splitlines()) == 2
    recorder.close()


def test_nothing_is_recorded_unless_asked():
    """The option is off by default."""
    assert parse_args([]).record is None
    assert parse_args(["--record", "x.csv"]).record == "x.csv"


def test_an_unopenable_record_path_exits_2_with_a_clear_error(tmp_path):
    """The folder does not exist: exit 2 naming the path, before any video is read."""
    path = tmp_path / "missing" / "live.csv"
    result = run_module(["--record", str(path)], {KEY_ENV: "A" * 43})
    assert result.returncode == 2
    assert "live.csv" in result.stderr
    assert not path.exists()


def test_a_zoomed_in_second_frame_reports_ds_above_1():
    """The second frame is a centre crop of the first, blown back up to full
    size, as when the drone moves toward the scene: ds is above 1."""
    scene = texture(WIDTH, HEIGHT)
    left, top = WIDTH // 20, HEIGHT // 20
    crop = scene[top : HEIGHT - top, left : WIDTH - left]
    zoomed = cv2.resize(crop, (WIDTH, HEIGHT), interpolation=cv2.INTER_LINEAR)
    tracker = LiveTracker(KEY, clock=lambda: START_S)
    tracker.datagram_for(frame_of(0, scene, START_S))
    message = verify_datagram(
        tracker.datagram_for(frame_of(1, zoomed, START_S + 0.03)), KEY, round(START_S * 1000)
    )
    assert message["ok"] is True
    assert message["ds"] == pytest.approx(1.11, abs=0.03)


def test_the_record_carries_ds_and_1_when_absent(tmp_path):
    """The ds column is the body's ds, or 1.0 for a body without one."""
    path = tmp_path / "live.csv"
    recorder = Recorder(path)
    recorder.write(sign_datagram(write_body(0, 1, 2, 0.0, 0.0, False), KEY))
    recorder.write(sign_datagram(write_body(1, 3, 4, 1.0, 2.0, True, 1.0125), KEY))
    recorder.close()
    lines = path.read_text().splitlines()
    assert lines[0] == "seq,ts,sent,dx,dy,ok,ds"
    assert [line.split(",")[6] for line in lines[1:]] == ["1.0", "1.0125"]
