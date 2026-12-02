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

YOLO26s finds the people in each frame and ByteTrack follows each one from frame to frame, through Ultralytics, on the Mac's GPU. Frames are shrunk to the Tello's 960 px first, and phone clips filmed in portrait are turned upright. Installing it brings PyTorch, about 1 GB. The model (20 MB) downloads into `drone/models/` the first time, which git ignores.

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

## Floor demo

The live view (HMDL-50): Gjallarhorn's video in Rerun with a box on each person, and a side panel with the people count, the drone's true height, the node's state, the ceiling alert, and "server lost". Start Gjallarhorn first, then, from `drone/`:

```
.venv/bin/python -m heimdall_drone.floor --relay-port <port> --broker <host> --ca ../infra/certs/ca.crt
```

It opens the Rerun viewer, waits for the relay, and stops 10 s after the video does (`--idle-s`), or at Ctrl-C. Only the newest frame is counted: when the count is slower than the video, older frames are dropped and the end line says how many. `--rrd file.rrd` saves to a file instead of opening a viewer. `--model camera/tello.json` undistorts each frame before the count; without it, frames are used as they come, which is all there is until a trustworthy model exists.

The server's feed comes from the broker (`docs/data-schema.md`, Server to drone laptop). It logs in as `floor-view`, a read-only login of its own, since the broker allows one connection per login and Gjallarhorn publishes as `tello-01`. The password is read from `MQTT_FLOOR_VIEW_PASSWORD` in the environment, which `.env.example` names, and never from a flag. `--broker`, `--port` and `--ca` default to `MQTT_HOST`, `MQTT_PORT` and `MQTT_CA_FILE`, so after `set -a; . ../.env; set +a` only `--relay-port` is needed. The server's public key is `keys/server.pub` (`--server-key`). With no broker, the video and the count work on their own and the panel shows "SERVER LOST".

What the panel shows is only what the server's signed messages say, checked in the schema's order (the form, the signature, the body, then replay and a `ts` within 5 s of this laptop's clock); a message that fails is dropped, counted, and logged by reason, never shown. The laptop never works out a node state, a correction, or an alert of its own (decision 0008):

- **Node:** the server's state, with REJECTED and TAMPER loud at the top. With no valid node state for 15 s it reads SERVER LOST.
- **Height:** shown as corrected only when the message says so, the node's state is `ok`, and the server is not lost. Otherwise it reads NOT CORRECTED. With no altitude message for 1 s (about 10 missed; they come about 10 a second) it reads none: the drone is on the ground, or the server has no drone state.
- **Ceiling alert:** the server's `ceiling_alert`, with the room left, shown even when the height is not corrected.

The broker's ACL (`infra/mosquitto/acl`) must have a `floor-view` user that may only read `heimdall/v1/node/+/state` and `heimdall/v1/drone/tello-01/altitude`, which the server work (HMDL-16) adds with its password in `infra/mosquitto/start.sh`; until it does the broker delivers nothing and the panel reads SERVER LOST. This only reads Gjallarhorn's relay and the broker's feed: it never opens the Tello's own ports, never sends the drone a command, and publishes nothing.

## Tests

```
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

The tests make their own video with PyAV, so they need no drone and no recordings: H.264 sent over UDP as Gjallarhorn relays it, and MP4 files as a recording is saved. Three tests run the real model, two of them on Ultralytics' own photo of a street with 4 people in it (`bus.jpg`, shipped with the package). They skip when `drone/models/yolo26s.pt` (the default model) is missing, so `pytest` passes offline and never downloads the model; run `python -m heimdall_drone.clips --file clip.mp4` once online to fetch it, then they run.

## Checked so far

- Gjallarhorn's 960x720 test clip (`gjallarhorn/fixtures/synthetic/`), sent to the reader over UDP in 1460-byte datagrams at 30 fps as Gjallarhorn's fake Tello does: 90 of 90 frames, 29.9 fps, longest gap 0.043 s, none corrupt. The same clip as an MP4: 90 frames at 30.0 fps.
- People count: all 4 people in Ultralytics' bus photo, as a 10-frame clip, in every frame. YOLOv8n found only 3 there. YOLO26s is the default: on the 2026-11-24 people clips (two people, 2,212 frames) it counted exactly 2 in 93% of frames and a person too many in 2%, against 89% and 5% for YOLOv8s and 87% and 12% for YOLO11s, at 12 to 14 ms a frame for all three on the Mac's GPU. Stored sideways with a phone's portrait flag, it still counts 4; the same video without the flag, left sideways, counts 2, which is why frames are turned upright first. No real test clips yet: the 10 for the check are still to be filmed.
- Floor demo, with no broker: the bus photo sent as H.264 at 30 fps to the relay port, one frame per packet, 300 frames: 281 shown at about 28 fps (26 ms a frame for the count and the display), 19 dropped while the model's first run warmed up. In an earlier run's saved Rerun file the panel read "People: 4" and "SERVER LOST" and the boxes were labelled person 1 to 4. The server's feed is checked only against messages signed in the tests, not against a real server or broker.
- Not yet checked: a live flight, and the relay's delay, which must stay under 0.3 s. Both wait for Gjallarhorn's relay (HMDL-45), which also sets the port and how a recording stores each frame's time.
