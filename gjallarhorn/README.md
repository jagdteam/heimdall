# Gjallarhorn

Gjallarhorn lives in heimdall as the drone demo's only connection to the Ryze Tello. It is a desktop app (Electron, TypeScript) that flies the Tello from a laptop with an Xbox controller or keyboard. It is for internal test builds only, not for any app store.

## Status

What works now:

- Connect over the drone's Wi-Fi.
- Hold-to-takeoff (1 s), land, and emergency stop (0.5 s hold).
- Reset after a lost link.
- Crash detection (motors stopped mid-flight).
- A fake drone for testing without flying.
- A JSONL flight log per flight (every command, reply, state packet at about 10 Hz, stick frame and pilot action) and an HTML flight report.
- Video (HMDL-45): the Video button relays the drone's raw H.264 to `127.0.0.1:11112` for the vision code and records it as an MP4 next to the flight log. See "Video" below.
- Mark (HMDL-78, drift check): the Mark button, the M key or the Xbox Y button writes `{"type":"mark","n":1}` (then 2, 3 and so on) to the current flight log and shows "Mark n" for 1 s. One mark per press, so holding Y gives one mark. The count starts at 1 for each new flight log, Mark works only while a flight is being recorded, and it never sends anything to the drone. The HTML flight report lists the marks with their times.
- A binary probe tool in `tools/tello-binary-probe/`.

The Android and iOS apps from the old plan are not built.

Run it: `npm install`, then `npm run dev -w @gjallarhorn/desktop`. For the fake drone, run `npm run fake-tello` in one terminal and `npm run desktop:fake` in another.

Test it: `npm test` and `npm run typecheck` from this folder.

## Video

Video starts by itself after **Connect** (one retry after 2 s if the drone does not answer); the **Video** button turns it off and on again. Gjallarhorn sends `streamon`, then for every video datagram from the drone (port 11111):

1. It sends the datagram, unchanged, to `127.0.0.1:11112` at once. The vision code reads it there: from `drone/`, `python -m heimdall_drone --relay-port 11112`. Nothing listening there is fine; the datagrams are dropped.
2. It cuts the stream into frames and writes them to `flight-<date>-<time>.mp4`, next to that flight's `.jsonl` log. The MP4 is fragmented, so a crash loses at most the last second. Switching Video on again in the same flight records a new file, `flight-<date>-<time>-2.mp4` and so on, so nothing is overwritten.

Press it again (or Disconnect, Reset or close the app) to stop. The flight log gets `video-start`, `video-first-frame` and `video-stop` lines; `video-stop` has the frame and datagram counts.

How frame times line up with the state log:

- A frame's time is when the datagram holding its last byte arrived, read with `Date.now()`. drone/'s reader times frames the same way.
- The MP4 counts time from the first frame. The `video-first-frame` line gives that frame's `epochMs`, on the same `Date.now()` clock as every log line's `t`. So a frame's wall-clock time is `epochMs + its MP4 time`, and it can be set against the `state` lines directly.
- State lines are written when each state packet arrives, so both sides are arrival times on one clock. The 50 ms check (HMDL-45) is measured on a live flight.

To try it with the fake drone, start it with the test clip instead of `npm run fake-tello`: `npm start -w @gjallarhorn/fake-tello -- --video ../../fixtures/synthetic/testsrc-960x720-3s.h264` (the path is from `tools/fake-tello/`).

## Drone state to the server

Gjallarhorn can republish each Tello state packet, about 10 a second, as a signed message to the server over MQTT with TLS (`docs/data-schema.md`, Drone state). It is off unless all four of these are set in the environment (the repo's `.env.example` lists them): `MQTT_HOST`, `MQTT_TELLO_01_PASSWORD`, `MQTT_CA_FILE` and `DRONE_PRIVATE_KEY_PATH`. `MQTT_PORT` is optional and defaults to 8883. If one is missing, the app logs one line naming the missing variables (never their values) and publishes nothing. A relative path is taken from the repo root.

- Only real flights publish. In pretend mode (fake-tello) nothing is sent unless `GJALLARHORN_PUBLISH_PRETEND=1`.
- When the broker is not reachable, packets are dropped and counted, not queued. Publishing problems are logged and never affect flying.
- Make the signing key once, on the drone laptop: `npm run make-drone-key`. It writes `keys/tello-01.pem` (private, never committed) and `keys/tello-01.pub` (public, committed), and refuses to overwrite either.

## Layout

- `packages/tello-core/` : platform-free TypeScript: commands, queue, rc loop, state parser, session, H.264 helpers
- `packages/transport-node/` : the Node UDP transport that carries those commands to the drone
- `apps/desktop/` : Electron app
- `tools/fake-tello/` : Node UDP simulator of the drone for testing without hardware
- `tools/tello-binary-probe/` : probe for the drone's binary protocol (see its README)
- `fixtures/` : one synthetic test video clip (no real captures yet)

See `ARCHITECTURE.md` for how the parts fit together.

## Setup

```
npm install
npm test
```

## Safety

Fly indoors only. Any pilot must hold an FAA TRUST certificate (free, online) before flying.
