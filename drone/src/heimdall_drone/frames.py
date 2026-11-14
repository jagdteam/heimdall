"""The Tello's H.264 video, arriving in pieces, turned into whole frames with
the time each one arrived."""

import logging
from collections import deque
from dataclasses import dataclass

import av
import numpy as np

# FFmpeg prints a line for every broken frame it conceals; H264Frames counts
# them instead (corrupt and errors), so a lossy link does not flood the terminal.
av.logging.set_level(av.logging.PANIC)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Frame:
    """One decoded video frame. index counts the frames its source has given,
    from 0. time_s is in seconds: from the relay, the wall clock (time.time())
    when the frame's last byte arrived; from a recording, the time since the
    recording started."""

    index: int
    time_s: float
    video: av.VideoFrame

    @property
    def _quarter_turns(self) -> int:
        """How many quarter turns counterclockwise the frame is shown turned by:
        its video's rotation flag, in degrees, as a phone flags a portrait clip."""
        return round(self.video.rotation / 90)

    @property
    def width(self) -> int:
        """The frame's width in pixels, upright."""
        return self.video.height if self._quarter_turns % 2 else self.video.width

    @property
    def height(self) -> int:
        """The frame's height in pixels, upright."""
        return self.video.width if self._quarter_turns % 2 else self.video.height

    def bgr(self, max_side: int | None = None) -> np.ndarray:
        """The frame upright as a height x width x 3 array of blue, green, red
        bytes, the layout OpenCV and the vision steps after this one take. With
        max_side, it is first shrunk so its longer side is at most that many
        pixels; a frame already that small is left its own size."""
        width, height = self.video.width, self.video.height
        longest = max(width, height)
        if max_side is not None and longest > max_side:
            scale = max_side / longest
            # Even sizes, which every pixel format FFmpeg converts through accepts.
            width = max(2, 2 * int(width * scale / 2))
            height = max(2, 2 * int(height * scale / 2))
        image = self.video.reformat(width=width, height=height, format="bgr24").to_ndarray()
        # np.rot90 turns counterclockwise by 90 per step, as the flag counts.
        return np.ascontiguousarray(np.rot90(image, self._quarter_turns))


class H264Frames:
    """Decodes a raw H.264 stream (Annex B, as the Tello sends on port 11111
    and Gjallarhorn relays) fed in pieces of any size. A frame comes out once
    the next one starts, since only then is it known to be whole; flush() gives
    the last one. Frames before the first keyframe are skipped, since they
    cannot be decoded without it."""

    def __init__(self) -> None:
        """Starts with nothing fed and no keyframe seen."""
        self._decoder = av.CodecContext.create("h264", "r")
        # (byte offset just past the piece, the piece's time) for each piece not
        # yet fully handed to the decoder, oldest first.
        self._pieces: deque[tuple[int, float]] = deque()
        self._fed = 0
        self._parsed = 0
        self._keyframe_seen = False
        self._count = 0
        # Packets dropped before the first keyframe, frames FFmpeg decoded but
        # marked corrupt (data was lost, and it filled the gap), and packets it refused.
        self.skipped = 0
        self.corrupt = 0
        self.errors = 0

    def feed(self, data: bytes, time_s: float) -> list[Frame]:
        """Takes the next piece of the stream, which arrived at time_s, and
        returns every frame it completed."""
        if not data:
            # An empty datagram carries nothing, and parse(b"") would end the stream.
            return []
        self._fed += len(data)
        self._pieces.append((self._fed, time_s))
        return self._decode_all(self._decoder.parse(data))

    def flush(self) -> list[Frame]:
        """Returns the frames still held at the end of the stream: the last
        one, which no next frame will complete."""
        frames = self._decode_all(self._decoder.parse(b""))
        try:
            frames += self._frames(self._decoder.decode(None), self._newest_time())
        except av.error.FFmpegError as error:
            self.errors += 1
            log.warning("the decoder refused the end of the stream: %s", error)
        return frames

    def _decode_all(self, packets: list[av.Packet]) -> list[Frame]:
        """Decodes each whole frame's packet the parser cut from the stream."""
        frames: list[Frame] = []
        for packet in packets:
            frames += self._decode(packet)
        return frames

    def _decode(self, packet: av.Packet) -> list[Frame]:
        """Decodes one packet, timed by the piece its last byte came in.
        A packet the decoder refuses is logged, counted, and dropped, never
        raised, so one broken piece on a lossy link does not stop the stream."""
        self._parsed += packet.size
        time_s = self._time_of_byte(self._parsed)
        if not self._keyframe_seen and not packet.is_keyframe:
            self.skipped += 1
            return []
        self._keyframe_seen = True
        try:
            return self._frames(self._decoder.decode(packet), time_s)
        except av.error.FFmpegError as error:
            self.errors += 1
            log.warning(
                "the decoder refused %d bytes after frame %d, so they were dropped: %s",
                packet.size,
                self._count,
                error,
            )
            return []

    def _frames(self, decoded: list[av.VideoFrame], time_s: float) -> list[Frame]:
        """Numbers each decoded frame in turn and gives it time_s, counting
        those FFmpeg marks corrupt. They still come out: the next steps see the
        damage, and a keyframe soon replaces it."""
        frames = []
        for video in decoded:
            self.corrupt += video.is_corrupt
            frames.append(Frame(self._count, time_s, video))
            self._count += 1
        return frames

    def _time_of_byte(self, offset: int) -> float:
        """The time of the piece holding the stream's byte just before offset.
        Pieces wholly before it are let go; the piece holding it is kept, since
        the next frame may start in it."""
        while len(self._pieces) > 1 and self._pieces[0][0] < offset:
            self._pieces.popleft()
        return self._pieces[0][1]

    def _newest_time(self) -> float:
        """The time of the newest piece, for frames the decoder held back."""
        return self._pieces[-1][1] if self._pieces else 0.0
