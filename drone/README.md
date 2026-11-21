# drone

The ungraded demo: a Ryze Tello flown from a laptop with no GPS, shown on a self-hosted TAK map in iTAK and ATAK-CIV. It is not part of the graded CS244P device, and it is kept in this folder so the node stays clean.

Gjallarhorn (`gjallarhorn/`) is the only program that talks to the Tello. It flies it, records each flight, and relays the raw video to a local UDP port. The code here only reads from Gjallarhorn and never opens the Tello's own ports (8890, 11111).

Vision work here started once the Progress Report was in (2026-11-13). Drone flights and the rest of step 7 may start before the vertical slice runs end to end; every flight session starts with the drone on the table, connected and its video reaching the reader, before any takeoff (decision 0022 in the team brain). It grows in checked steps (decision 0007):

1. Read Gjallarhorn's video relay and recorded flights as frames with their times (this package, HMDL-46).
2. Calibrate the Tello's camera and undistort its frames (HMDL-47).
3. The floor demo: live video with a YOLO people count, the drone's true height, and the node's state (HMDL-50).

## Set up

Python 3.12 or newer (PyAV 19 needs it), in this folder's own virtualenv. From `drone/`:

```
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

PyAV brings its own FFmpeg, so nothing else needs installing.

## Read the video

From a recorded flight's MP4:

```
.venv/bin/python -m heimdall_drone --file flight.mp4
```

From Gjallarhorn's relay, with the port it relays to. Start this first: it waits for the relay, then stops 5 s after the video does (`--idle-s`), or at Ctrl-C.

```
.venv/bin/python -m heimdall_drone --relay-port <port>
```

Either one prints a line on what came through, for example:

```
90 frames, 960x720, 0.000 s to 2.967 s, 30.0 fps, longest gap 0.033 s
```

From the relay, the line also counts frames skipped before the first keyframe (frames that cannot be decoded on their own), frames FFmpeg decoded but marked corrupt (data was lost and it filled the gap; they still come out), and packets it refused.

In code, `read_recording(path)` and `RelayReader(port).frames(idle_s)` both yield `Frame`s (a `RelayReader` reads one stream): `index` counts from 0, `time_s` is the frame's time, and `bgr()` gives it as an OpenCV-style array. A frame's time differs by source:

- **Relay:** the wall clock (`time.time()`) when the frame's last byte arrived, so it lines up with Gjallarhorn's state log on the same laptop. A thread takes each datagram off the port as it arrives and stamps it, so the time stays right even when frames are read slowly. A frame comes out only once the next one starts, since only then is it known to be whole: one frame later, 33 ms at the Tello's 30 fps.
- **Recording:** seconds from the recording's first frame.

A reader slower than 30 fps falls further behind and holds every datagram meanwhile. Live steps that cannot keep up, such as the people count (HMDL-50), should drop old frames and keep the newest.

## Tests

```
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

The tests make their own video with PyAV, so they need no drone and no recordings: H.264 sent over UDP as Gjallarhorn relays it, and MP4 files as a recording is saved.

## Checked so far

- Gjallarhorn's 960x720 test clip (`gjallarhorn/fixtures/synthetic/`), sent to the reader over UDP in 1460-byte datagrams at 30 fps as Gjallarhorn's fake Tello does: 90 of 90 frames, 29.9 fps, longest gap 0.043 s, none corrupt. The same clip as an MP4: 90 frames at 30.0 fps.
- Not yet checked: a live flight, and the relay's delay, which must stay under 0.3 s. Both wait for Gjallarhorn's relay (HMDL-45), which also sets the port and how a recording stores each frame's time.
