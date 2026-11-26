"""Made-up video for the tests: H.264 the way the Tello and Gjallarhorn's relay
send it, and MP4 files the way a recording is saved. Each frame is one flat
gray, 8 levels brighter than the one before, so a test can tell from a decoded
frame which one it is."""

import io
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

WIDTH, HEIGHT = 160, 120
# The Tello's own frame rate.
FPS = 30
# Frame i is gray level i * STEP, so up to 32 frames stay below 256.
STEP = 8
# The size of each UDP datagram the Tello sends its video in.
DATAGRAM = 1460


def gray_level(index: int) -> int:
    """The gray level frame index is drawn with."""
    return index * STEP


def frame_index(gray: float) -> int:
    """Which frame a decoded frame's mean gray level belongs to; compression
    moves the level by a little, never by half a step."""
    return round(gray / STEP)


def _add_frames(
    container: av.container.OutputContainer,
    count: int,
    keyframe_every: int,
    first_pts: int = 0,
    image: np.ndarray | None = None,
    rotation: int = 0,
) -> None:
    """Encodes count flat gray frames into container with no B-frames, as the
    Tello sends, and a keyframe every keyframe_every frames, the first one
    stamped first_pts frames from the clock's start. With image (rows of RGB
    bytes), every frame is that image instead; rotation flags the stream to be
    shown turned by that many degrees."""
    options = {"preset": "ultrafast", "tune": "zerolatency", "g": str(keyframe_every), "bf": "0"}
    stream = container.add_stream("libx264", rate=FPS, options=options)
    height, width = (HEIGHT, WIDTH) if image is None else image.shape[:2]
    stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
    if rotation:
        stream.set_display_rotation(rotation)
    for index in range(count):
        if image is None:
            picture = np.full((HEIGHT, WIDTH, 3), gray_level(index), np.uint8)
        else:
            picture = image
        video = av.VideoFrame.from_ndarray(picture, format="rgb24")
        video.pts, video.time_base = first_pts + index, Fraction(1, FPS)
        container.mux(stream.encode(video))
    container.mux(stream.encode(None))


def h264_stream(count: int, keyframe_every: int = 10) -> bytes:
    """count frames as a raw H.264 Annex B byte stream, as on the Tello's port 11111."""
    buffer = io.BytesIO()
    with av.open(buffer, "w", format="h264") as container:
        _add_frames(container, count, keyframe_every)
    return buffer.getvalue()


def datagrams(stream: bytes) -> list[bytes]:
    """stream cut into DATAGRAM-byte pieces, as the Tello sends it over UDP."""
    return [stream[start : start + DATAGRAM] for start in range(0, len(stream), DATAGRAM)]


def frame_ends(stream: bytes) -> list[int]:
    """The byte offset just past each frame of an Annex B stream, as FFmpeg's
    parser cuts it."""
    parser = av.CodecContext.create("h264", "r")
    ends, offset = [], 0
    for packet in parser.parse(stream) + parser.parse(b""):
        offset += packet.size
        ends.append(offset)
    return ends


def write_mp4(path: Path, count: int, first_pts: int = 0) -> Path:
    """Writes count frames at FPS to an MP4 file at path, its first frame
    first_pts frames into the file's clock, and returns path."""
    with av.open(str(path), "w", format="mp4") as container:
        _add_frames(container, count, keyframe_every=10, first_pts=first_pts)
    return path


def write_image_mp4(path: Path, image: np.ndarray, count: int, rotation: int = 0) -> Path:
    """Writes image (rows of RGB bytes, even width and height) as count frames
    of an MP4 at path, flagged to be shown turned by rotation degrees the way a
    phone flags a portrait video (-90), and returns path."""
    with av.open(str(path), "w", format="mp4") as container:
        _add_frames(container, count, keyframe_every=10, image=image, rotation=rotation)
    return path


def corner_image() -> np.ndarray:
    """A 120 x 160 black RGB image with a white block in its top left quarter,
    so a test can see which way a frame was turned."""
    image = np.zeros((HEIGHT, WIDTH, 3), np.uint8)
    image[: HEIGHT // 2, : WIDTH // 2] = 255
    return image


def bright_quarter(image: np.ndarray) -> str:
    """Which quarter of image is brightest: top left, top right, bottom left, or bottom right."""
    height, width = image.shape[0] // 2, image.shape[1] // 2
    quarters = {
        "top left": image[:height, :width],
        "top right": image[:height, width:],
        "bottom left": image[height:, :width],
        "bottom right": image[height:, width:],
    }
    return max(quarters, key=lambda name: quarters[name].mean())
