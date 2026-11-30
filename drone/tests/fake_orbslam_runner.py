"""A stand-in for the ORB-SLAM3 runner that speaks its protocol, so the bridge is
tested without Docker. Run as:

    python fake_orbslam_runner.py <vocabulary> <settings yaml> <width> <height> <fps>

It reads raw BGR24 frames of the given size from stdin and prints one JSON line
per frame: state NOT_INITIALIZED with no pose for the first 3 frames, then OK
with a camera that moves 1 cm along x per frame. Every 15 frames it prints a map
of points, and at frame 5 one deliberately broken line. Every line names map 0.

Two environment variables, for tests only: FAKE_RUNNER_LOG names a file that
gets one "index first-byte" line per frame received, so a test can see which
frames arrived and in what order; FAKE_RUNNER_DELAY_S makes each frame take that
long, to play a runner that cannot keep up. FAKE_RUNNER_NEW_MAP_AT=k plays
ORB-SLAM3 losing tracking for good at frame k: from there every line names map
1, and that map starts like the first, 3 frames NOT_INITIALIZED, then OK from x = 0.
FAKE_RUNNER_CLIMB=u also moves the camera up u map units a frame (up is -y)."""

import json
import os
import sys
import time

# Frames before the fake "initialises", as ORB-SLAM3 needs a few to start.
NOT_INITIALIZED_FRAMES = 3
# A map line is printed after every this many frames.
MAP_EVERY = 15


def read_exactly(stream, size: int) -> bytes:
    """Reads size bytes from stream, or fewer at the end of the input."""
    data = b""
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            break
        data += chunk
    return data


def pose_at(index: int, climb: float = 0.0) -> list[float]:
    """A row-major camera-to-world 4x4 with no rotation, at x = 1 cm per
    frame, rising climb a frame."""
    return [1, 0, 0, 0.01 * index, 0, 1, 0, -climb * index, 0, 0, 1, 0, 0, 0, 0, 1]


def emit(line: str) -> None:
    """Prints one stdout line and flushes, so the bridge sees it at once."""
    print(line, flush=True)


def main() -> int:
    """Answers each frame on stdin until it ends; returns 0."""
    width, height = int(sys.argv[3]), int(sys.argv[4])
    log_path = os.environ.get("FAKE_RUNNER_LOG")
    delay_s = float(os.environ.get("FAKE_RUNNER_DELAY_S", "0"))
    new_map_at = int(os.environ.get("FAKE_RUNNER_NEW_MAP_AT", "-1"))
    climb = float(os.environ.get("FAKE_RUNNER_CLIMB", "0"))
    log = open(log_path, "w") if log_path else None  # noqa: SIM115
    index = map_id = 0
    while True:
        frame = read_exactly(sys.stdin.buffer, width * height * 3)
        if len(frame) < width * height * 3:
            break
        if log:
            log.write(f"{index} {frame[0]}\n")
            log.flush()
        time.sleep(delay_s)
        map_id = 1 if 0 <= new_map_at <= index else 0
        in_map = index - new_map_at if map_id else index
        tracking = in_map >= NOT_INITIALIZED_FRAMES
        state = "OK" if tracking else "NOT_INITIALIZED"
        pose = pose_at(in_map, climb) if tracking else None
        t = index / float(sys.argv[5])
        emit(json.dumps({"i": index, "t": t, "state": state, "pose": pose, "map": map_id}))
        if index == 5:
            emit("this line is not json")
        if (index + 1) % MAP_EVERY == 0:
            points = [[0.1 * k, 0.0, 1.0 + 0.1 * k] for k in range(index + 1)]
            emit(json.dumps({"i": index, "points": points, "map": map_id}))
        index += 1
    # The real runner ends with the active map's points. When ORB-SLAM3 lost
    # tracking and started a new map, that map can be empty (A1, 2026-11-30).
    emit(json.dumps({"i": max(index - 1, 0), "points": [], "map": map_id}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
