# Gjallarhorn

Gjallarhorn is a controller app for the Ryze Tello drone, built from scratch. It talks to the drone over its Wi-Fi network using the text SDK (the drone's simple command language). The goal is live video, flight controls, a heads-up display, photo and video recording, gamepad support and scripted moves, on Android, desktop and later iOS. It is for internal test builds only, not for any app store.

## Status

C0 scaffold; nothing flies yet.

## Layout (planned)

- `packages/tello-core/` : platform-free TypeScript: commands, queue, rc loop, state parser, session, H.264 helpers
- `apps/desktop/` : Electron app
- `apps/mobile/` : Expo app with a local native module for sockets, video and gamepad
- `tools/fake-tello/` : Node UDP simulator of the drone for testing without hardware
- `fixtures/` : real captures (video and state logs)

Only `packages/tello-core/` exists so far. See `ARCHITECTURE.md`.

## Setup

```
npm install
npm test
```

## Safety

Fly indoors only. Any pilot must hold an FAA TRUST certificate (free, online) before flying.
