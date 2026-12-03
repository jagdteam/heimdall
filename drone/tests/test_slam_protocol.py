"""Tests for the runner's line protocol and the frame queue in front of it:
what a line from the runner may hold, and how frames wait for the runner."""

import json
import threading

import pytest

from heimdall_drone.slam.frame_queue import FrameQueue
from heimdall_drone.slam.protocol import parse_line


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


def test_parse_line_reads_the_map_id_when_there_is_one():
    """The runner names the map each frame and each map of points belongs to;
    an older runner without it gives None."""
    frame = parse_line('{"i": 3, "t": 0.1, "state": "OK", "pose": null, "map": 2}')
    assert frame.map_id == 2
    assert parse_line('{"i": 3, "t": 0.1, "state": "OK", "pose": null}').map_id is None
    assert parse_line('{"i": 3, "t": 0.1, "state": "OK", "pose": null, "map": null}').map_id is None
    assert parse_line('{"i": 14, "points": [[1, 2, 3]], "map": 2}').map_id == 2
    assert parse_line('{"i": 14, "points": [[1, 2, 3]]}').map_id is None
