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
- A binary probe tool in `tools/tello-binary-probe/`.

The Android and iOS apps from the old plan are not built.

Run it: `npm install`, then `npm run dev -w @gjallarhorn/desktop`. For the fake drone, run `npm run fake-tello` in one terminal and `npm run desktop:fake` in another.

Test it: `npm test` and `npm run typecheck` from this folder.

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
