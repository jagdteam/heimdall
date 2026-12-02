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

## Keep-out signal

`heimdall_drone.depth.keepout` (HMDL-94, decision 0007 step 7) turns each depth map of the front camera, plus the people count's person boxes for the same frame, into a keep-out signal. It is shown only: nothing here moves the drone.

- **Whole frame, in slices.** The picture is split into 7 vertical slices like a radar sweep, each judged on its own, so a near wall at the edge is not lost in an open room. A slice is blocked when its 5th-percentile distance is under 1 m, a person in it is under 2 m, or under half its pixels have a depth. The low percentile, not the nearest pixel, so one noisy pixel is not an obstacle.
- **Over time.** The signal starts UNKNOWN. It raises KEEP_OUT on 2 flagged frames of the last 3, says CLEAR only after 5 clear frames in a row, and turns UNKNOWN when its newest depth is over 0.5 s old. An unreadable frame is never clear.
- **Collapsed frames.** On about 1 frame in 20, Depth Anything V2 Small squashes the whole picture into a flat sheet near the lens. A frame whose depth spreads under 0.35 m with its median under 0.6 m is skipped: it neither raises nor clears.
- **Suggested turn.** The smallest turn in place that faces an open slice, positive to the right as the Tello's `cw`, with how far that way is open. Never a sideways slide: the camera cannot see beside the drone.
- **Floor.** The camera cannot see below the drone, so `climb_needed_m` uses the Tello's downward sensor: under 0.5 m above the floor, it says how far to climb.

The distances come from `heimdall_drone.depth.model`: Depth Anything V2 Metric Indoor, Small by default (about 15 depth maps a second on an Apple M5, the model alone), or Base with `--model base` (steadier, about 5.5 a second). The scale setting fixes the model's constant error on the Tello's lens once step 5 measures it. To run both over a recorded flight:

```
.venv/bin/python -m heimdall_drone.depth.run flight.mp4 --log flight.jsonl --video keepout.mp4 --pictures out/
```

It prints the model's speed, the nearest thing in view over the clip, each change of the signal with why and the suggested turn, and, with the flight's Gjallarhorn log, when the drone was under 0.5 m above the floor. `--video` writes every frame as the camera with red under 1 m and amber from 1 to 2 m beside a top-down map with the blocked slices and the suggested heading; `--pictures` saves one at each change and every 5 s. The first run downloads the model (about 100 MB) from Hugging Face. Footage and the pictures made from it stay out of git (decision 0009).

## Tests

```
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

The tests make their own video with PyAV, so they need no drone and no recordings: H.264 sent over UDP as Gjallarhorn relays it, and MP4 files as a recording is saved. Three tests run the real model, two of them on Ultralytics' own photo of a street with 4 people in it (`bus.jpg`, shipped with the package). They skip when `drone/models/yolov8s.pt` is missing, so `pytest` passes offline and never downloads the model; run `python -m heimdall_drone.clips --file clip.mp4` once online to fetch it, then they run.

## Checked so far

- Gjallarhorn's 960x720 test clip (`gjallarhorn/fixtures/synthetic/`), sent to the reader over UDP in 1460-byte datagrams at 30 fps as Gjallarhorn's fake Tello does: 90 of 90 frames, 29.9 fps, longest gap 0.043 s, none corrupt. The same clip as an MP4: 90 frames at 30.0 fps.
- People count: all 4 people in Ultralytics' bus photo, as a 10-frame clip, in every frame. YOLOv8n found only 3 there, so YOLOv8s is the default. Stored sideways with a phone's portrait flag, it still counts 4; the same video without the flag, left sideways, counts 2, which is why frames are turned upright first. No real test clips yet: the 10 for the check are still to be filmed.
- Not yet checked: a live flight, and the relay's delay, which must stay under 0.3 s. Both wait for Gjallarhorn's relay (HMDL-45), which also sets the port and how a recording stores each frame's time.
