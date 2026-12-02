"""Pictures written out as an H.264 MP4, so a run can be watched afterwards."""

from pathlib import Path

import av
from PIL import Image


class VideoWriter:
    """Writes pictures as an H.264 MP4 at the given frame rate."""

    def __init__(self, path: Path, fps: int) -> None:
        """Opens the file; the size comes from the first picture."""
        self._container = av.open(str(path), mode="w")
        self._stream: av.VideoStream | None = None
        self._fps = fps

    def add(self, picture: Image.Image) -> None:
        """Adds one picture as the next frame."""
        if self._stream is None:
            self._stream = self._container.add_stream("h264", rate=self._fps)
            # yuv420p halves the colour resolution, so the size must be even.
            self._stream.width = picture.width // 2 * 2
            self._stream.height = picture.height // 2 * 2
            self._stream.pix_fmt = "yuv420p"
        size = (self._stream.width, self._stream.height)
        frame = av.VideoFrame.from_image(picture.convert("RGB").crop((0, 0, *size)))
        for packet in self._stream.encode(frame):
            self._container.mux(packet)

    def close(self) -> None:
        """Flushes the encoder and closes the file."""
        if self._stream is not None:
            for packet in self._stream.encode():
                self._container.mux(packet)
        self._container.close()
