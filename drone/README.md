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

## Measure drift in a recorded flight

The drift tracker (drift-hold plan, step C1) measures how far the picture slides while the drone hovers with the sticks at zero, and takes turns out with the yaw in the drone's state packet, so what is left is drift. Give it a flight's Gjallarhorn log and its MP4:

```
.venv/bin/python -m heimdall_drone.drift flight.jsonl flight.mp4
```

For the 5 minute flight of 2026-11-16 (`flight-20261116-145134`) it prints:

```
frames: 10086 after the first, 16 could not be followed
turn check: 73 one-second windows turned 5 degrees or more; the picture slid -14.6 px per degree of yaw (correlation -0.96); drift below uses -14.6
still before takeoff, worst 5 s of 6.7 s: picture moved dx -0.4 px, dy -3.3 px
hover 22:53:34.950 UTC, 4.5 s: picture slid dx +64.9 px, dy -11.8 px; yaw +0.0 deg (turn -0.0 px); drift dx +64.9 px, dy -11.8 px
hover 22:54:01.485 UTC, 4.9 s: picture slid dx -142.8 px, dy +138.5 px; yaw +0.0 deg (turn -0.0 px); drift dx -142.8 px, dy +138.5 px
hover 22:54:11.776 UTC, 4.7 s: picture slid dx +215.0 px, dy -30.9 px; yaw -1.0 deg (turn +14.6 px); drift dx +200.4 px, dy -30.9 px
hover 22:55:55.517 UTC, 3.4 s: picture slid dx -25.0 px, dy -37.9 px; yaw -1.0 deg (turn +14.6 px); drift dx -39.6 px, dy -37.9 px
```

- Each frame's slide is the median move of up to 200 corners followed from the frame before (Lucas-Kanade optical flow), keeping only corners that land back where they started when followed back. Positive dx is right, positive dy is down. A frame with fewer than 10 corners followed adds nothing and is counted.
- A hover runs from 1 s after the sticks center (the drone settles) to the next stick move or the landing, and counts when the sticks stayed centered 4 s or more.
- **Turn check:** over every one-second window that turned 5 degrees or more, how closely the picture's slide follows the logged yaw. A right turn (yaw up) slides the scene left, about 14.6 px per degree. A close fit shows the logged yaw follows the camera's real turns.
- **Still check:** the drone sits on the floor with the video on before takeoff, so the picture should not move. The plan's bar is under 5 px per 5 s.

`--frames out.csv` also writes every frame: its time (seconds since 1970, the same clock as the log), slide, yaw, and the slide left once that frame's turn is taken out.

It runs at about 21 frames a second on a laptop (8 min for the 5 minute flight), slower than the Tello's 30, so the live tracker (step C3) needs it faster.

## Count people

YOLOv8s finds the people in each frame and ByteTrack follows each one from frame to frame, through Ultralytics, on the Mac's GPU. Frames are shrunk to the Tello's 960 px first, and phone clips filmed in portrait are turned upright. Installing it brings PyTorch, about 1 GB. The model (22 MB) downloads into `drone/models/` the first time, which git ignores.

One clip:

```
.venv/bin/python -m heimdall_drone.clips --file clip.mp4
```

```
clip.mp4: counted 3 (3 in 92% of 300 frames)
```

A clip's count is the one held for the most frames, so a person missed for a moment does not change it; a tie goes to the lower count.

The check (decision 0007 step 3) is the right count in at least 9 of the 10 test clips; `test-clips.md` is the shot list and how to film them. The clips sit in a team Drive folder, never in git, filmed only with the consent of everyone in them (decision 0009). Next to them, `clips.csv` gives each clip and how many people are in view for most of it:

```
clip,people
kitchen-3.mp4,3
hall-empty.mov,0
```

```
.venv/bin/python -m heimdall_drone.clips --clips <folder>/clips.csv
```

It reads the manifest and checks every clip is there before counting, prints each clip's line as soon as it is counted, and then, for example, `9 of 10 clips right, 9 needed: pass`, and exits 1 on a fail.

Ultralytics sends anonymous usage reports online by default; loading the people count turns them off for that run, without changing your Ultralytics settings. On macOS, PyAV and OpenCV (which Ultralytics brings) each bundle FFmpeg's camera-capture library, so Python prints a warning about duplicate `AVFFrameReceiver` classes. Nothing here captures from a camera, so it is harmless.

## Tests

```
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

The tests make their own video with PyAV, so they need no drone and no recordings: H.264 sent over UDP as Gjallarhorn relays it, and MP4 files as a recording is saved. Three tests run the real model, two of them on Ultralytics' own photo of a street with 4 people in it (`bus.jpg`, shipped with the package). They skip when `drone/models/yolov8s.pt` is missing, so `pytest` passes offline and never downloads the model; run `python -m heimdall_drone.clips --file clip.mp4` once online to fetch it, then they run.

## Checked so far

- Gjallarhorn's 960x720 test clip (`gjallarhorn/fixtures/synthetic/`), sent to the reader over UDP in 1460-byte datagrams at 30 fps as Gjallarhorn's fake Tello does: 90 of 90 frames, 29.9 fps, longest gap 0.043 s, none corrupt. The same clip as an MP4: 90 frames at 30.0 fps.
- Drift tracker on `flight-20261116-145134`: the three hovers a first script measured on 2026-11-16 (+58/-12, -142/+138, +215/-31 px) read +64.9/-11.8, -142.8/+138.5, and +215.0/-30.9 px. The first differs by 7 px, mostly because that script started one frame later, inside the hover's fastest slide. The still check reads at most 3.3 px in 5 s. The made-up test video (a scene panned 2 px a frame) reads within 5% of its pan.
- People count: all 4 people in Ultralytics' bus photo, as a 10-frame clip, in every frame. YOLOv8n found only 3 there, so YOLOv8s is the default. Stored sideways with a phone's portrait flag, it still counts 4; the same video without the flag, left sideways, counts 2, which is why frames are turned upright first. No real test clips yet: the 10 for the check are still to be filmed.
- Not yet checked: a live flight, and the relay's delay, which must stay under 0.3 s. Both wait for Gjallarhorn's relay (HMDL-45), which also sets the port and how a recording stores each frame's time.
