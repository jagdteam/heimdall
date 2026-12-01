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

Gjallarhorn relays to one port, and only one program can read a port. For two readers at once, start a copy first, and point each reader at its own copy port:

```
.venv/bin/python -m heimdall_drone.video_copy --listen 11112 --to 11116 --to 11117
```

It sends every datagram on unchanged, in order, to each `--to` port, logs a count every 10 s, and runs until Ctrl-C. It refuses the Tello's own ports and its own listen port.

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

## Room map (ORB-SLAM3)

`python -m heimdall_drone.slam` feeds the drone's video to the ORB-SLAM3 runner (the `heimdall-orbslam3` Docker image, built in `drone/slam/orbslam3/`) and shows the camera, its path, the map points, the video, and the tracking state live in the Rerun viewer. It speaks the runner's protocol: raw BGR24 frames (960x720) on its stdin, JSON lines on its stdout, its log on stderr, which is passed through.

From a recorded flight (every frame is fed):

```
.venv/bin/python -m heimdall_drone.slam --file flight.mp4
```

Live, from a copy port of Gjallarhorn's relay (default 11116, see the video copy above). A runner slower than the drone drops the oldest waiting frames, which are counted:

```
.venv/bin/python -m heimdall_drone.slam --relay-port 11116
```

`--rrd room.rrd` saves a file instead of opening the viewer (open it later with `rerun room.rrd`). `--fps` (default 30), `--width` and `--height` (default 960 and 720), `--vocabulary` and `--settings` (paths inside the image) and `--runner-cmd` (default `docker run --rm -i heimdall-orbslam3`; the vocabulary, settings, width, height, and fps are added after it) can be changed. It ends with a line such as `2093 frames sent, 0 dropped, 64.7% of 2093 results OK, 2315 points in the last map, 1 new map, first locked at 10.9 s` (the 2026-11-24 flight A1, about 45 s for its 70 s with `--cpus=2`). ORB-SLAM3 runs several threads, so the same flight gives a few points more or less each run: A1 tracked between 64.7% and 71.2% of frames over seven runs. Ctrl-C or the video ending closes the runner's stdin, waits 5 s, then kills it. The camera shown in 3D uses an approximate pinhole (fx=fy=920), not the calibration. The tests use `tests/fake_orbslam_runner.py`, so they need no Docker.

**The screen.** The viewer opens on one layout: the 3D map on the left, three quarters of the width, on a dark background, with the map's points coloured by height from blue (low) to amber (high), the camera's path in pink, and the camera with its picture; beside it the status, the drone's camera, and the share of frames tracked. Rerun's side panels start collapsed; the per-frame state (`slam/state`) stays in the recording but off the screen. Cmd and = (Ctrl and = elsewhere) makes everything bigger for a room. Live, the colours use the camera's own up, which the Tello's downward camera tilts by about 12 degrees; the metres view below recolours with the fitted up and lays a grid on the floor, one line every 0.5 m.

**Starting and losing the map.** With one camera, ORB-SLAM3 starts its map only after the camera slides sideways in front of something with detail; turning in place gives it no depth to start from (the 2026-11-30 hand-held clip sat at 0% for its first 27 s). The viewer's `slam/status` panel says what to do: before the first tracked frame, slide sideways slowly facing something detailed; then `Tracking`; and after more than 1 s without tracking, that it is lost and how to get it back. The terminal prints `locked on after X s` once, at the first tracked frame.

**One map at a time.** When ORB-SLAM3 loses tracking for good it starts a new map, with its own origin and size. The runner names the map on every line, and on a new map the viewer clears the old path and points and notes it in `slam/maps`, so pieces of different maps are never drawn together. The summary counts the new maps. An image built before 2026-11-30 does not name its maps: then nothing is cleared and the count stays 0, so rebuild it.

**In metres, from a recorded flight.** One camera gives the map's shape but not its size. With `--flight-log`, Gjallarhorn's log of the same flight, the map's height is fitted to the Tello's own height above takeoff, and the path, points and camera are shown in metres at the end of the run, with a 1 m bar:

```
.venv/bin/python -m heimdall_drone.slam --file flight.mp4 --flight-log flight.jsonl
```

It prints a line such as `scale: 3.38 m per map unit from the Tello's height (R² 0.95, 1346 points)`, or `no scale:` and why. Only tracked frames in the air count, and the fit is refused under 0.5 m of climb or an R² under 0.8, so a hand-held clip (no height) or a flight at one height gives no scale; on both 2026-11-30 tape flights the tracked takeoff was climb enough. The map's up is fitted from the heights too, because the Tello's camera points about 12 degrees down: taking the camera's own axes as level refused both of those flights. The map's unit changes every run, so the scale does too; distances in metres should not. On A1, three runs before that change gave 3.45, 4.00 and 3.99 m per unit, and the same flight 1.61 to 1.64 m wide and 0.97 to 1.08 m from start to end; one run after it gave 3.38. Against tape marks on the floor (2026-11-30, 17:10 flight), the gap between the marks at 3.07 m and 1.96 m from the board came out 1.11 m for 1.12 m; the 0.84 m gap to the next mark came out 0.67 m, and the drone landed 39 cm short of that mark. When a log holds several videos, the recording must keep its Gjallarhorn file name, so the right one is used. Live it is not used yet.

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

## Quick live map (shape only)

A fast stand-in for the ORB-SLAM3 room map (HMDL-89), for the demo: it tracks corners frame to frame, works out the camera's motion between keyframes, and triangulates a sparse map, shown in Rerun with the camera's picture. With one camera and no trusted calibration yet, the path has the right shape but no real scale, and it drifts over a long flight: there is no loop closing.

```
.venv/bin/python -m heimdall_drone.slam_lite --file flight.mp4
.venv/bin/python -m heimdall_drone.slam_lite --relay-port 11116   # live, from a video copy
```

`--rrd map.rrd` saves to a file instead of opening the viewer. On the 2026-11-24 flight A1 it tracked 90.6% of 2,093 frames and ran about 3.5 times faster than the video. Live, a frame that arrived more than 0.5 s before its turn is skipped and counted, so a slower laptop shows where the drone is now.

## Room map on the demo laptop (Windows)

The map runs on the laptop that flies, since the video exists only there. From `drone/`, on the branch the laptop flies from, with this branch merged in:

1. `uv sync --extra dev` (adds Rerun).
2. For ORB-SLAM3, Docker Desktop must be running. Build the image once, about 10 to 20 minutes and 5 GB: `docker build -t heimdall-orbslam3 slam/orbslam3`. Check it on a recording before flying: `uv run python -m heimdall_drone.slam --file flight.mp4`.
3. Start the map before the video, so it is listening: `uv run python -m heimdall_drone.slam --relay-port 11116 --runner-cmd "docker run --rm -i --cpus=2 heimdall-orbslam3"`. `--cpus=2` leaves the rest of the laptop to Gjallarhorn and the beacon finder. Without Docker, run the quick map on the same port instead: `uv run python -m heimdall_drone.slam_lite --relay-port 11116`. Only one program can read a port, so run one map at a time.
4. The Rerun window opens when the map starts. Start it before takeoff, then click back on Gjallarhorn: Hold and Home mode turn off when Gjallarhorn's window loses focus.
