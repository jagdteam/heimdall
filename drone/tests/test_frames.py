"""Tests for H264Frames: H.264 arriving in pieces comes out as whole frames,
in order, each with the time its last byte arrived."""

import numpy as np

from heimdall_drone.frames import H264Frames
from tests.samples import DATAGRAM, HEIGHT, WIDTH, datagrams, frame_ends, frame_index, h264_stream


def feed_all(frames: H264Frames, pieces: list[bytes]) -> list:
    """Feeds each piece with its position as its time, then flushes, and
    returns every frame that came out."""
    out = []
    for position, piece in enumerate(pieces):
        out += frames.feed(piece, float(position))
    return out + frames.flush()


def indexes(frames: list) -> list[int]:
    """Which made-up frame each decoded frame is, from its gray level."""
    return [frame_index(frame.bgr().mean()) for frame in frames]


def test_every_frame_comes_out_once_in_order():
    """30 frames fed in datagrams come out as 30 frames, numbered and in order."""
    out = feed_all(H264Frames(), datagrams(h264_stream(30)))
    assert indexes(out) == list(range(30))
    assert [frame.index for frame in out] == list(range(30))


def test_a_frame_is_held_until_the_next_one_starts_then_flush_gives_the_last():
    """A frame is known to be whole only once the next starts, so the last
    one waits for flush()."""
    stream = datagrams(h264_stream(3))
    frames = H264Frames()
    before_flush = [frame for piece in stream for frame in frames.feed(piece, 0.0)]
    assert indexes(before_flush) == [0, 1]
    assert indexes(frames.flush()) == [2]


def test_each_frame_has_the_time_of_the_datagram_holding_its_last_byte():
    """Every frame's time is that of the datagram its last byte came in,
    worked out here from where the parser cuts the stream."""
    stream = h264_stream(30)
    expected = [float((end - 1) // DATAGRAM) for end in frame_ends(stream)]
    out = feed_all(H264Frames(), datagrams(stream))
    assert [frame.time_s for frame in out] == expected


def test_pieces_cut_exactly_at_frame_ends_time_each_frame_by_its_own_piece():
    """When each piece is exactly one frame, each frame has its own piece's
    time, not the next one's."""
    stream = h264_stream(10)
    ends = frame_ends(stream)
    pieces = [stream[start:end] for start, end in zip([0, *ends[:-1]], ends, strict=True)]
    out = feed_all(H264Frames(), pieces)
    assert [frame.time_s for frame in out] == [float(position) for position in range(10)]


def test_one_piece_holding_many_frames_gives_them_all():
    """A piece with many frames in it gives all but the last, with its time."""
    out = H264Frames().feed(h264_stream(12), 5.0)
    assert indexes(out) == list(range(11))
    assert all(frame.time_s == 5.0 for frame in out)


def test_an_empty_piece_changes_nothing():
    """An empty datagram neither cuts the frame being received short nor
    gives a frame."""
    stream = h264_stream(3)
    frames = H264Frames()
    out = frames.feed(stream[:-5], 1.0) + frames.feed(b"", 2.0) + frames.feed(stream[-5:], 3.0)
    out += frames.flush()
    assert indexes(out) == [0, 1, 2]
    assert frames.corrupt == 0


def test_joining_mid_stream_skips_frames_until_a_keyframe():
    """Frames before the first keyframe cannot be decoded, so they are
    skipped and counted, not refused."""
    pieces = datagrams(h264_stream(30, keyframe_every=10))
    frames = H264Frames()
    out = feed_all(frames, pieces[len(pieces) // 2 :])
    # Keyframes are frames 0, 10, and 20; the second half starts after 10.
    assert indexes(out) == list(range(20, 30))
    assert [frame.index for frame in out] == list(range(10))
    assert frames.skipped > 0
    assert frames.errors == 0


def test_a_broken_piece_never_stops_the_stream_and_its_frames_are_counted():
    """A damaged piece gives a frame FFmpeg marks corrupt, which is counted,
    and every frame from the next keyframe on comes out whole."""
    stream = h264_stream(30, keyframe_every=10)
    # Small pieces, so the one broken in the middle falls between keyframes 10 and 20.
    pieces = [stream[start : start + 100] for start in range(0, len(stream), 100)]
    pieces[len(pieces) // 2] = bytes(range(100))
    frames = H264Frames()
    out = feed_all(frames, pieces)
    assert indexes(out)[-10:] == list(range(20, 30))
    assert frames.corrupt >= 1


def test_flush_with_nothing_fed_gives_nothing():
    """Flushing before any video arrived gives no frames and no error."""
    frames = H264Frames()
    assert frames.flush() == []
    assert frames.errors == 0


def test_bgr_gives_the_frame_as_rows_of_blue_green_red_bytes():
    """bgr() is the height x width x 3 byte array OpenCV takes."""
    frame = H264Frames().feed(h264_stream(2), 0.0)[0]
    image = frame.bgr()
    assert image.shape == (HEIGHT, WIDTH, 3)
    assert image.dtype == np.uint8
    assert (frame.width, frame.height) == (WIDTH, HEIGHT)
