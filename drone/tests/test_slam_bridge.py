"""Tests for the ORB-SLAM3 bridge: frames go to the runner's stdin in order, its
JSON lines come back as poses and maps, and the Rerun viewer gets them. The
runner is tests/fake_orbslam_runner.py, so none of this needs Docker."""

import json
import os
import re
import shlex
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import pytest

from heimdall_drone.recording import read_recording
from heimdall_drone.slam.__main__ import DEFAULT_RUNNER_CMD, main, split_command
from heimdall_drone.slam.bridge import SlamBridge
from heimdall_drone.slam.frame_queue import FrameQueue
from heimdall_drone.slam.protocol import FrameResult, MapPoints, parse_line
from tests.samples import (
    HEIGHT,
    WIDTH,
    corner_image,
    datagrams,
    frame_index,
    h264_stream,
    write_image_mp4,
    write_mp4,
)
from tests.test_relay import free_port, send_later

FAKE = Path(__file__).with_name("fake_orbslam_runner.py")
FAKE_ARGV = [sys.executable, str(FAKE)]
# The same command as one --runner-cmd string, quoted the way this OS reads it.
FAKE_CMD = subprocess.list2cmdline(FAKE_ARGV) if os.name == "nt" else shlex.join(FAKE_ARGV)
SIZE = ["--width", str(WIDTH), "--height", str(HEIGHT)]


class RecordingViewer:
    """A viewer that keeps what it is given, so a test can read it back."""

    def __init__(self) -> None:
        """Starts empty."""
        self.images: list[int] = []
        self.results: list[FrameResult] = []
        self.maps: list[MapPoints] = []

    def log_image(self, index: int, bgr: np.ndarray) -> None:
        """Keeps the index of each image."""
        self.images.append(index)

    def log_result(self, result: FrameResult) -> None:
        """Keeps each frame's result."""
        self.results.append(result)

    def log_map(self, points: MapPoints) -> None:
        """Keeps each map."""
        self.maps.append(points)

    def close(self) -> None:
        """Nothing to close."""


def run_fake(frames, viewer, drop_old=False, fps=30.0) -> object:
    """Runs the bridge on frames with the fake runner and returns its stats."""
    command = [*FAKE_ARGV, "vocabulary.txt", "settings.yaml"]
    return SlamBridge(command, WIDTH, HEIGHT, fps, viewer, drop_old).run(frames)


def test_every_frame_of_a_recording_reaches_the_runner_in_order(tmp_path, monkeypatch):
    """20 frames in, the runner reads the same 20, in order and at the right size."""
    log = tmp_path / "received.txt"
    monkeypatch.setenv("FAKE_RUNNER_LOG", str(log))
    stats = run_fake(read_recording(write_mp4(tmp_path / "f.mp4", 20)), RecordingViewer())
    received = [line.split() for line in log.read_text().splitlines()]
    assert [int(i) for i, _ in received] == list(range(20))
    assert [frame_index(float(first)) for _, first in received] == list(range(20))
    assert (stats.frames_sent, stats.frames_dropped) == (20, 0)


def test_a_frame_of_another_size_is_resized_to_the_runners(tmp_path, monkeypatch):
    """The runner reads width x height x 3 bytes a frame, so a bigger frame is shrunk to fit."""
    log = tmp_path / "received.txt"
    monkeypatch.setenv("FAKE_RUNNER_LOG", str(log))
    command = [*FAKE_ARGV, "v.txt", "s.yaml"]
    frames = read_recording(write_mp4(tmp_path / "f.mp4", 6))
    stats = SlamBridge(command, 80, 60, 30.0, RecordingViewer(), False).run(frames)
    assert stats.frames_sent == 6
    assert len(log.read_text().splitlines()) == 6


def test_poses_and_points_are_parsed_and_logged(tmp_path):
    """The first 3 frames have no pose, the rest have a 4x4; the map arrives with its points."""
    viewer = RecordingViewer()
    run_fake(read_recording(write_mp4(tmp_path / "f.mp4", 20)), viewer)
    assert [r.index for r in viewer.results] == list(range(20))
    assert [r.state for r in viewer.results[:4]] == ["NOT_INITIALIZED"] * 3 + ["OK"]
    assert all(r.pose is None for r in viewer.results[:3])
    assert viewer.results[10].pose.shape == (4, 4)
    assert viewer.results[10].pose[0, 3] == pytest.approx(0.10)
    assert [m.index for m in viewer.maps] == [14]
    assert viewer.maps[0].points.shape == (15, 3)
    assert viewer.images == list(range(20))


def test_a_broken_line_is_skipped_and_counted(tmp_path):
    """The fake prints one line that is not JSON; every real line still comes through."""
    viewer = RecordingViewer()
    stats = run_fake(read_recording(write_mp4(tmp_path / "f.mp4", 20)), viewer)
    assert stats.bad_lines == 1
    assert len(viewer.results) == 20


def test_the_summary_numbers(tmp_path):
    """20 frames, 17 of them OK, 15 points in the last map, one map, and
    tracking from frame 3 (0.1 s)."""
    stats = run_fake(read_recording(write_mp4(tmp_path / "f.mp4", 20)), RecordingViewer())
    assert stats.summary() == (
        "20 frames sent, 0 dropped, 85.0% of 20 results OK, 15 points in the last map, "
        "0 new maps, first locked at 0.1 s"
    )


@pytest.mark.parametrize(
    "line",
    [
        "not json",
        "[1, 2]",
        '{"i": 1}',
        '{"i": 1, "t": 0.0, "state": "OK", "pose": [1, 2, 3]}',
        '{"i": 1, "points": [[1, 2]]}',
    ],
)
def test_parse_line_refuses_what_is_not_the_protocol(line):
    """A line that does not fit the protocol raises ValueError, which the reader logs and skips."""
    with pytest.raises(ValueError):
        parse_line(line)


def test_parse_line_reads_both_kinds_of_line():
    """A frame line gives its pose (or none), a map line its points."""
    lost = parse_line('{"i": 7, "t": 0.2, "state": "LOST", "pose": null}')
    assert (lost.index, lost.state, lost.pose) == (7, "LOST", None)
    pose = parse_line(json.dumps({"i": 8, "t": 0.3, "state": "OK", "pose": list(range(16))}))
    assert pose.pose[1, 0] == 4
    assert parse_line('{"i": 14, "points": [[1, 2, 3]]}').points.tolist() == [[1, 2, 3]]


def test_a_queue_that_drops_keeps_the_newest_two_and_counts_the_rest():
    """Five frames put with nobody taking: the oldest 3 are dropped."""
    queue = FrameQueue(size=2, drop_oldest=True)
    for item in range(5):
        queue.put(item)
    assert queue.dropped == 3
    assert [queue.get(), queue.get()] == [3, 4]


def test_a_queue_that_does_not_drop_makes_the_sender_wait():
    """From a file every frame is fed: a full queue holds the sender until a frame is taken."""
    queue = FrameQueue(size=2, drop_oldest=False)
    queue.put(0)
    queue.put(1)
    sender = threading.Thread(target=queue.put, args=(2,))
    sender.start()
    sender.join(timeout=0.2)
    assert sender.is_alive()
    assert queue.get() == 0
    sender.join(timeout=5)
    assert not sender.is_alive()
    assert queue.dropped == 0


def test_a_closed_queue_gives_what_is_left_then_none():
    """After close, the feeder drains the queue and then stops."""
    queue = FrameQueue(size=2, drop_oldest=False)
    queue.put(0)
    queue.close()
    assert [queue.get(), queue.get()] == [0, None]


def test_a_slow_runner_never_holds_the_live_video_back(tmp_path, monkeypatch, capsys):
    """From the relay, a runner taking 0.1 s a frame misses frames: they are dropped and
    counted, and sent plus dropped is every frame the video had."""
    monkeypatch.setenv("FAKE_RUNNER_DELAY_S", "0.1")
    port = free_port()
    sender = send_later(port, datagrams(h264_stream(30)), delay_s=0.5)
    code = main(
        ["--relay-port", str(port), "--idle-s", "1.0", "--rrd", str(tmp_path / "live.rrd")]
        + ["--runner-cmd", FAKE_CMD, *SIZE]
    )
    sender.join()
    assert code == 0
    sent, dropped = map(
        int, re.search(r"(\d+) frames sent, (\d+) dropped", capsys.readouterr().out).groups()
    )
    assert dropped > 0
    assert sent + dropped == 30


def test_the_tellos_own_ports_are_refused_for_the_relay(capsys):
    """Only Gjallarhorn opens ports 8890 and 11111, so the bridge never does."""
    for port in ("8890", "11111"):
        assert main(["--relay-port", port, "--runner-cmd", "false"]) == 2
    assert "Gjallarhorn" in capsys.readouterr().err


def test_rrd_writes_a_file_and_the_summary_is_printed(tmp_path, capsys):
    """From a recording with --rrd, the run saves a Rerun file and prints the summary line."""
    mp4 = write_mp4(tmp_path / "f.mp4", 20)
    out = tmp_path / "map.rrd"
    code = main(["--file", str(mp4), "--rrd", str(out), "--runner-cmd", FAKE_CMD, *SIZE])
    assert code == 0
    assert out.stat().st_size > 0
    assert "20 frames sent, 0 dropped, 85.0% of 20 results OK, 15 points" in capsys.readouterr().out


def test_a_missing_recording_exits_1(tmp_path, caplog):
    """A recording that is not there exits 1 and names the file."""
    code = main(
        ["--file", str(tmp_path / "gone.mp4"), "--rrd", str(tmp_path / "x.rrd")]
        + ["--runner-cmd", FAKE_CMD, *SIZE]
    )
    assert code == 1
    assert "gone.mp4" in caplog.text


def test_a_runner_command_splits_the_same_way_on_posix_and_windows():
    """A Windows path keeps its backslashes and a quoted one with spaces stays one argument."""
    assert split_command("docker run --rm -i image", posix=True) == [
        "docker",
        "run",
        "--rm",
        "-i",
        "image",
    ]
    windows = r'python "C:\Program Files\fake runner.py" -x'
    assert split_command(windows, posix=False) == [
        "python",
        r"C:\Program Files\fake runner.py",
        "-x",
    ]


def test_the_default_runner_command_is_an_argument_list():
    """Never a shell string, so Docker Desktop on Windows gets the same arguments."""
    assert DEFAULT_RUNNER_CMD == ["docker", "run", "--rm", "-i", "heimdall-orbslam3"]


def test_the_runners_stderr_is_passed_through(tmp_path, capfd):
    """What the runner logs on stderr shows on ours, and does not stall the run."""
    script = tmp_path / "noisy.py"
    script.write_text(
        "import sys\nsys.stderr.write('runner log line\\n')\nsys.stdin.buffer.read()\n"
    )
    bridge = SlamBridge(
        [sys.executable, str(script)], WIDTH, HEIGHT, 30.0, RecordingViewer(), False
    )
    bridge.run(read_recording(write_mp4(tmp_path / "f.mp4", 3)))
    assert "runner log line" in capfd.readouterr().err


def test_opening_the_live_viewer_uses_rerun_spawn_as_it_is(monkeypatch):
    """Without --rrd the viewer is spawned. The call must fit rerun's own
    spawn signature (a wrong keyword crashed the live demo path once), and it
    must spawn the viewer for this recording, not the global one."""
    import inspect

    import rerun as rr

    from heimdall_drone.slam.viewer import SlamViewer

    real = rr.spawn
    calls = []

    def checked_spawn(*args, **kwargs):
        """Fails like rerun would on a bad argument, and records the call."""
        inspect.signature(real).bind(*args, **kwargs)
        calls.append(kwargs)

    monkeypatch.setattr(rr, "spawn", checked_spawn)
    viewer = SlamViewer(WIDTH, HEIGHT, 30.0, None)
    assert len(calls) == 1
    assert calls[0]["recording"] is viewer._stream


def test_parse_line_reads_the_map_id_when_there_is_one():
    """The runner names the map each frame and each map of points belongs to;
    an older runner without it gives None."""
    frame = parse_line('{"i": 3, "t": 0.1, "state": "OK", "pose": null, "map": 2}')
    assert frame.map_id == 2
    assert parse_line('{"i": 3, "t": 0.1, "state": "OK", "pose": null}').map_id is None
    assert parse_line('{"i": 3, "t": 0.1, "state": "OK", "pose": null, "map": null}').map_id is None
    assert parse_line('{"i": 14, "points": [[1, 2, 3]], "map": 2}').map_id == 2
    assert parse_line('{"i": 14, "points": [[1, 2, 3]]}').map_id is None


def test_a_new_map_is_counted_and_shown_in_the_summary(tmp_path, monkeypatch):
    """The fake starts a second map at frame 10: one new map, and every frame
    from 10 on names map 1."""
    monkeypatch.setenv("FAKE_RUNNER_NEW_MAP_AT", "10")
    viewer = RecordingViewer()
    stats = run_fake(read_recording(write_mp4(tmp_path / "f.mp4", 20)), viewer)
    assert [r.map_id for r in viewer.results] == [0] * 10 + [1] * 10
    assert stats.new_maps == 1
    assert ", 1 new map" in stats.summary()


def test_without_a_new_map_none_is_counted(tmp_path):
    """One map the whole run: no new maps."""
    stats = run_fake(read_recording(write_mp4(tmp_path / "f.mp4", 20)), RecordingViewer())
    assert stats.new_maps == 0
    assert ", 0 new maps" in stats.summary()


def test_the_first_lock_is_announced_once_and_in_the_summary(tmp_path, caplog):
    """The fake tracks from frame 3, so 0.1 s at 30 fps: said once on the
    terminal, and again at the end of the summary line."""
    import logging

    caplog.set_level(logging.INFO, logger="heimdall_drone.slam")
    stats = run_fake(read_recording(write_mp4(tmp_path / "f.mp4", 20)), RecordingViewer())
    assert caplog.text.count("locked on after 0.1 s") == 1
    assert stats.summary().endswith(", first locked at 0.1 s")


def climbing_log(path: Path, cm_per_frame: float, frames: int = 40) -> Path:
    """A flight log whose Tello climbs cm_per_frame each 1/30 s from 10 cm,
    10 state lines a second, with the video's first frame at 1 s."""
    lines = [{"ms": 1000, "type": "video-first-frame", "file": "C:\\logs\\f.mp4"}]
    for step in range(int(frames / 3) + 2):
        ms = 1000 + 100 * step
        lines.append({"ms": ms, "type": "state", "h": 10 + cm_per_frame * 3 * step})
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    return path


def test_a_flight_log_gives_the_map_in_metres(tmp_path, monkeypatch, capsys):
    """The fake camera rises 0.01 map units a frame while the Tello climbs 2 cm
    a frame: 2 m per map unit, from the 37 tracked frames."""
    monkeypatch.setenv("FAKE_RUNNER_CLIMB", "0.01")
    mp4 = write_image_mp4(tmp_path / "f.mp4", corner_image(), 40)
    log = climbing_log(tmp_path / "f.jsonl", cm_per_frame=2.0)
    code = main(
        ["--file", str(mp4), "--flight-log", str(log), "--rrd", str(tmp_path / "m.rrd")]
        + ["--runner-cmd", FAKE_CMD, *SIZE]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert re.search(
        r"scale: 2\.00 m per map unit from the Tello's height \(R² 1\.00, 37 points\)", out
    )


def test_a_flight_log_without_climb_gives_no_scale(tmp_path, monkeypatch, capsys):
    """A Tello holding its height: no scale, and the reason."""
    monkeypatch.setenv("FAKE_RUNNER_CLIMB", "0.01")
    mp4 = write_image_mp4(tmp_path / "f.mp4", corner_image(), 40)
    log = climbing_log(tmp_path / "f.jsonl", cm_per_frame=0.0)
    code = main(
        ["--file", str(mp4), "--flight-log", str(log), "--rrd", str(tmp_path / "m.rrd")]
        + ["--runner-cmd", FAKE_CMD, *SIZE]
    )
    assert code == 0
    assert "no scale: the tracked frames climb 0.00 m, under 0.5 m" in capsys.readouterr().out


def test_a_flight_log_is_only_for_a_recording(tmp_path, capsys):
    """Live, the flight log is still being written, so it is refused."""
    log = climbing_log(tmp_path / "f.jsonl", cm_per_frame=2.0)
    assert main(["--relay-port", "11116", "--flight-log", str(log)]) == 2
    assert "--file" in capsys.readouterr().err


def test_a_flight_log_with_no_video_exits_1(tmp_path, caplog):
    """A log with no first video frame has no clock to line heights up with."""
    log = tmp_path / "f.jsonl"
    log.write_text('{"ms": 100, "type": "state", "h": 50}\n')
    code = main(
        ["--file", str(write_mp4(tmp_path / "f.mp4", 5)), "--flight-log", str(log)]
        + ["--rrd", str(tmp_path / "m.rrd"), "--runner-cmd", FAKE_CMD, *SIZE]
    )
    assert code == 1
    assert "video-first-frame" in caplog.text
