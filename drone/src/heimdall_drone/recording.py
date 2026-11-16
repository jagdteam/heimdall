"""Recorded flights: the frames of an MP4 from the team Drive, each with its
time from the start of the recording, so the vision steps can be tested off
the drone the same way they run on the relay."""

from collections.abc import Iterator
from pathlib import Path

import av

from heimdall_drone.frames import Frame


class RecordingError(Exception):
    """A recording that cannot be read: missing, not a video, or with frames
    that carry no time."""


def read_recording(path: Path) -> Iterator[Frame]:
    """Yields every frame of the video file at path in order, timed in seconds
    from the recording's first frame. Raises RecordingError, naming the file,
    when it cannot be opened, holds no video, or a frame has no time."""
    try:
        container = av.open(str(path))
    except (av.error.FFmpegError, OSError) as error:
        raise RecordingError(f"{path}: cannot open it as a video: {error}") from error
    with container:
        if not container.streams.video:
            raise RecordingError(f"{path}: holds no video")
        stream = container.streams.video[0]
        start: float | None = None
        for index, video in enumerate(container.decode(stream)):
            if video.time is None:
                raise RecordingError(f"{path}: frame {index} has no time")
            # The recording's own clock may not start at 0, so times count from its first frame.
            start = video.time if start is None else start
            yield Frame(index, video.time - start, video)
