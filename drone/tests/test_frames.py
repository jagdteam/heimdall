"""Tests for H264Frames: H.264 arriving in pieces comes out as whole frames,
in order, each with the time it was complete."""

import numpy as np

from heimdall_drone.frames import H264Frames
from tests.samples import HEIGHT, WIDTH, datagrams, frame_index, h264_stream


def feed_all(frames: H264Frames, pieces: list[bytes]) -> list:
    """Feeds each piece with its position as its time, then flushes at the next
    position, and returns every frame that came out."""
    out = []
    for position, piece in enumerate(pieces):
        out += frames.feed(piece, float(position))
    return out + frames.flush(float(len(pieces)))


def indexes(frames: list) -> list[int]:
    """Which made-up frame each decoded frame is, from its gray level."""
    return [frame_index(frame.bgr().mean()) for frame in frames]


def test_every_frame_comes_out_once_in_order():
    out = feed_all(H264Frames(), datagrams(h264_stream(30)))
    assert indexes(out) == list(range(30))
    assert [frame.index for frame in out] == list(range(30))


def test_a_frame_is_held_until_the_next_one_starts_then_flush_gives_the_last():
    stream = datagrams(h264_stream(3))
    frames = H264Frames()
    before_flush = [frame for piece in stream for frame in frames.feed(piece, 0.0)]
    assert indexes(before_flush) == [0, 1]
    assert indexes(frames.flush(1.0)) == [2]


def test_each_frame_has_the_time_its_last_piece_arrived():
    pieces = datagrams(h264_stream(30))
    out = feed_all(H264Frames(), pieces)
    times = [frame.time_s for frame in out]
    assert times == sorted(times)
    assert 0 < times[0] < len(pieces)
    # The last frame is complete only at the flush.
    assert times[-1] == len(pieces)


def test_one_piece_holding_many_frames_gives_them_all():
    out = H264Frames().feed(h264_stream(12), 5.0)
    assert indexes(out) == list(range(11))
    assert all(frame.time_s == 5.0 for frame in out)


def test_joining_mid_stream_skips_frames_until_a_keyframe():
    pieces = datagrams(h264_stream(30, keyframe_every=10))
    frames = H264Frames()
    out = feed_all(frames, pieces[len(pieces) // 2 :])
    # Keyframes are frames 0, 10, and 20; the second half starts after 10.
    assert indexes(out) == list(range(20, 30))
    assert [frame.index for frame in out] == list(range(10))
    assert frames.skipped > 0
    assert frames.errors == 0


def test_a_broken_piece_never_stops_the_stream():
    pieces = datagrams(h264_stream(30, keyframe_every=10))
    middle = len(pieces) // 2
    pieces[middle] = bytes(range(256)) * 5
    out = feed_all(H264Frames(), pieces)
    # Everything from the keyframe after the damage still comes out whole.
    assert indexes(out)[-10:] == list(range(20, 30))


def test_bgr_gives_the_frame_as_rows_of_blue_green_red_bytes():
    frame = H264Frames().feed(h264_stream(2), 0.0)[0]
    image = frame.bgr()
    assert image.shape == (HEIGHT, WIDTH, 3)
    assert image.dtype == np.uint8
    assert (frame.width, frame.height) == (WIDTH, HEIGHT)
