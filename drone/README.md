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

## Flight report

The flight report (HMDL-78, drift-check) lays one hover's tilt, speed, acceleration and front-camera drift side by side, so the camera's numbers can be checked against a tape measure. It also measures the picture's scale, so a drift toward or away from the wall shows. Charts need the optional `report` extra (matplotlib); without it everything else is still written and one line says so.

```
.venv/bin/pip install -e ".[report]"
.venv/bin/python -m heimdall_drone.drift.report flight.jsonl flight.mp4 --out report-dir \
    --wall-cm 200 [--live live.csv] [--min-hover 10]
```

`--wall-cm` is the tape-measured distance to a flat wall in front of the drone. `--live` is the live tracker's recorded CSV (columns seq, ts, sent, dx, dy, ok). `--min-hover` drops hovers shorter than that many seconds (default 10).

A hover runs from one Mark press to the next (marks 1 and 2, then 3 and 4). A log with no marks uses the stretches flown with the sticks at zero, as the drift tracker does; an odd number of marks is flagged and falls back to that. A hover with any stick off center inside it is flagged.

The top of the report holds the data checks: state packets a second, gaps over 250 ms, video frames and frames not followed, the first frame against video-start, marks found, and rc frames a second (every rc count added up, over the time from the first to the last rc event). Then one block per hover:

| Line | What it shows |
|---|---|
| height, turn | tof mean and h from start to end; yaw from start to end |
| tilt | the distinct pitch and roll values and the share of packets off zero (whole degrees only) |
| speed | the share of packets with vgx or vgy off zero, and the largest (almost always 0 on this drone) |
| accel | agx and agy mean and spread in milli-g after the ground bias (the mean before takeoff), and the double integral in metres (bias and noise, not position) |
| camera | raw slide dx, dy in px; drift dx with the turn removed; px per second; scale (above 1: the picture grew, the drone moved toward the scene), the product of 0.5 s steps (15 frames each, any under 0.5 s left at the end are dropped) because a tiny bias in every frame pair compounds over a hover; beside it the scale measured straight from the hover's first to last frame, with a note when the two differ by over 5% |
| camera cm | with `--wall-cm D`: sideways and up/down as px x D x tan(1/px per degree); forward/back as D x (1 - 1/scale), positive toward the wall |
| live tracker | with `--live`: the live slide summed over the hover and its difference to the camera slide, in % |

Files in `--out`: `report.md` (the printed text), `hover-N.csv` (one row per state packet with the camera's slide and scale building up), and `hover-N.png` (four panels on one time axis, marks as vertical lines). Lens distortion is not corrected, so centimeters are good to about 10% in the middle of the picture.

## Live tracker

The live tracker (drift-hold plan, step C3) reads the video from Gjallarhorn's relay and sends each frame's picture shift to Gjallarhorn as a signed UDP datagram. It only sends measurements, never drone commands.

**Key.** Make 32 random bytes as unpadded base64url, set it in the environment of the tracker and of Gjallarhorn, and never commit or print it. The tracker refuses to start without a valid key (under 32 bytes, padded, or not base64url).

```
export HEIMDALL_TRACKER_KEY=$(.venv/bin/python -c "import secrets,base64;print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip('='))")
```

**Run.** The relay is on 127.0.0.1:11112 and Gjallarhorn listens on 127.0.0.1:11113 by default. The tracker never opens 8890 or 11111.

```
.venv/bin/python -m heimdall_drone.drift.live --relay-port 11112 --gj-port 11113 --record live.csv
```

**Record.** `--record PATH` (optional, off by default) saves every message the tracker sends as one row of a CSV file, so a flight's live numbers can be checked afterwards. The header is `seq,ts,sent,dx,dy,ok,ds` (older files without `ds` still read, as 1.0); each row has the same values as that message's body (`ts` and `sent` in UTC milliseconds, `ok` as `true` or `false`). A row is written after its message is sent and flushed at once, so recording never changes what is sent or when, and a crash keeps what was written. An existing file is replaced. If the file cannot be opened the tracker exits with code 2 before reading any video.

**Message.** One datagram per frame: the body, a dot, and the signature, which is the unpadded base64url of HMAC-SHA256 of the body's bytes.

```
{"v":1,"seq":0,"ts":1800000000123,"sent":1800000000160,"dx":1.25,"dy":-0.5,"ok":true}.<signature>
```

- `seq` counts messages from 0. `ts` is when the frame arrived and `sent` when the message left, in UTC milliseconds.
- `dx`, `dy` are the picture's shift since the previous frame in full-frame (960x720) pixels, raw: turns are not taken out, Gjallarhorn does that. Positive dx is right, positive dy is down.
- `ok` is false, with dx and dy 0, for the first frame and any frame no shift could be read from.
- `ds` (optional, always the last field) is the picture's scale since the previous frame: above 1 the drone moved toward the scene. It is a finite number above 0, and absent means 1.0 (it is left out when the scale could not be fitted). The version stays 1; `verify_datagram` returns `ds` as 1.0 when absent. Example ending: `..."ok":true,"ds":1.0125}`.
- `verify_datagram(datagram, key, now_ms, max_age_ms=500, last_seq=None)` in `drift/tracker_message.py` is the reference check. It returns the body or raises `Refused` with a reason: `malformed`, `bad_mac`, `too_old` (now minus `ts`), or `not_newer` (`seq` not above `last_seq`).

**Speed and scale.** Each frame is measured at 0.75 size (720x540) and the shift scaled back up. On `flight-20261116-145134` the hover totals stay within 10% or 5 px of full size (hover 2: dx -129.8 against -142.8), where half size read up to 33% low. Over the whole flight it runs at 32.9 frames a second including decoding, against 21 at full size. The margin over the Tello's 30 is thin.

**Skip rule.** The tracker never works through a backlog. The video is decoded on one thread and measured on another; when more than one decoded frame is waiting, it drops all but the newest and measures the shift between the last frame it measured and that newest one, so the shift across the gap is kept and no movement is lost. `seq` counts messages sent, so skipped frames leave no gap in it. The skipped total is logged when the tracker stops.

**Measured** (60 s replay of `flight-20261116-145134`, 0.75 scale, signed messages checked by `verify_datagram`):

- 29.16 messages a second on average, worst 1 s window 4 (one hiccup at 48 s).
- Age (receive time minus `ts`): median 62 ms, p95 84 ms, max 178 ms; 22 of 1804 messages were over 100 ms. Before the skip rule, a slow moment built a backlog that grew to about 5 s.
- 25 frames skipped of 1830. Refusals 0, and a datagram with one changed byte was refused (`bad_mac`).
- Accuracy when every 2nd frame is processed (a simulated skip): hovers 1, 3 and 4 stay within 10% or 5 px of full size; hover 2's dx is off by 14.5 px against a 14.3 px limit.

So the tracker does not always keep every message under 100 ms. Gjallarhorn's 0.5 s age cutoff (`max_age_ms`) is the safety line: an older message is refused. How accurate the drift reading really is gets judged by drift-hold C2 (tape marks) and C5 (real hold flights), not by this replay.

**Test with no drone.** Send a recording to the relay port as Gjallarhorn does, then watch the tracker's output:

```
.venv/bin/python -m heimdall_drone.drift.replay flight.mp4 --port 11112 --seconds 60
```

## Find the beacon

While armed, the node blinks its orange (D2) and blue (D4) LEDs together at 2 Hz, 250 ms on and 250 ms off (HMDL-93). The beacon finder looks for that blink in the Tello's picture so Gjallarhorn's Home mode can turn toward the node. Colour and shape are too blurred in the Tello's video to use, so the blink is the signal.

**How.** Each frame is shrunk to 480x360. Over the last 1 s of frames, every pixel's brightness (the brightest of blue, green, red, so the blue LED counts) is fitted with a 2 Hz wave by least squares. A pixel is blinking when the wave's swing is at least 6 gray levels, the wave explains at least half of its brightness changes, and its swing is at least a quarter of the picture's strongest. Steady lamps and windows have no swing; other rates and single flickers fit badly (on test scenes, 1.75 to 2.25 Hz passes, 1.5 and 2.5 Hz do not). Blinking pixels are grouped into blobs. The beacon is the strongest blob together with every blob within 0.08 of the picture's width of it that blinks in phase with it (at most 60 degrees apart in the cycle): the board's LEDs, which merge into one blob from about 2 m, and the glow and reflections their blink throws close around them. Farther blobs are left out: the Tello's video has a keyframe every second, and textured edges far away pulse with it and with sway, enough to pass the blink test (first Home flight, 2026-12-01). The beacon's centre is the strength-weighted centre of its blobs. Nothing is reported until 0.75 s of video has been seen. One frame takes about 18 ms on the laptop.

**Tee.** Only one program can listen on the relay's port, so the tee listens on 11112 and passes every datagram on unchanged to SLAM (11116) and the finder (11117).

```
.venv/bin/python -m heimdall_drone.beacon.tee
.venv/bin/python -m heimdall_drone.beacon.live --relay-port 11117 --gj-port 11114 --record beacon.csv
```

**Message.** The live tracker's envelope and key (`HEIMDALL_TRACKER_KEY`), one datagram per measured frame to 127.0.0.1:11114, with `ds` always present: `{"v":1,"seq":..,"ts":..,"sent":..,"dx":..,"dy":..,"ok":..,"ds":..}`. `dx`, `dy` are the beacon's centre from the picture's centre in full-frame pixels, + right and + down. `ds` is how big the board looks: the diameter in full-frame pixels of a disc as big as all the beacon's blobs together, so it grows as the drone comes closer (always over 1 when found, 1.0 when not). Home mode lands when it reaches the Set home size. `ok` is false, with dx, dy 0, when no beacon is seen.

**Recorded flight.** Prints, per second, frames found and the median dx, dy, ds where found; `--csv` saves a row per frame and `--debug-mp4` the shrunk frames with every blinking blob ringed and the beacon's blobs ringed thicker.

```
.venv/bin/python -m heimdall_drone.beacon.offline --file flight.mp4 --csv beacon.csv --debug-mp4 beacon-debug.mp4
```

So far this is checked only on made-up scenes (with H.264 compression), not yet on a real flight.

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
.venv/bin/pip install -e ".[dev,report]"
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

The tests make their own video with PyAV, so they need no drone and no recordings: H.264 sent over UDP as Gjallarhorn relays it, and MP4 files as a recording is saved. Three tests run the real model, two of them on Ultralytics' own photo of a street with 4 people in it (`bus.jpg`, shipped with the package). They skip when `drone/models/yolov8s.pt` is missing, so `pytest` passes offline and never downloads the model; run `python -m heimdall_drone.clips --file clip.mp4` once online to fetch it, then they run.

## Checked so far

- Gjallarhorn's 960x720 test clip (`gjallarhorn/fixtures/synthetic/`), sent to the reader over UDP in 1460-byte datagrams at 30 fps as Gjallarhorn's fake Tello does: 90 of 90 frames, 29.9 fps, longest gap 0.043 s, none corrupt. The same clip as an MP4: 90 frames at 30.0 fps.
- Drift tracker on `flight-20261116-145134`: the three hovers a first script measured on 2026-11-16 (+58/-12, -142/+138, +215/-31 px) read +64.9/-11.8, -142.8/+138.5, and +215.0/-30.9 px. The first differs by 7 px, mostly because that script started one frame later, inside the hover's fastest slide. The still check reads at most 3.3 px in 5 s. The made-up test video (a scene panned 2 px a frame) reads within 5% of its pan.
- People count: all 4 people in Ultralytics' bus photo, as a 10-frame clip, in every frame. YOLOv8n found only 3 there, so YOLOv8s is the default. Stored sideways with a phone's portrait flag, it still counts 4; the same video without the flag, left sideways, counts 2, which is why frames are turned upright first. No real test clips yet: the 10 for the check are still to be filmed.
- Not yet checked: a live flight, and the relay's delay, which must stay under 0.3 s. Both wait for Gjallarhorn's relay (HMDL-45), which also sets the port and how a recording stores each frame's time.
