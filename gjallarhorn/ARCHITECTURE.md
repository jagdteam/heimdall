# Architecture

Monorepo using npm workspaces, TypeScript strict.

```
<repo>/
  packages/tello-core/   pure TS, no platform imports
    transport.ts         interface UdpTransport { send(port, bytes); onMessage(port, cb); close() }
    commands.ts          typed SDK 1.3 command builders + ranges
    queue.ts             one pending ack; land/emergency first; no retry on flight cmds; 0.1 s spacing
    rc-loop.ts           50 ms rc sender, stale-input neutral, keepalive
    state.ts             tolerant key:val parser -> TelloState
    link.ts              degraded at 500 ms / lost at 2 s without state
    session.ts           state machine: idle > connecting > sdk > takingoff > flying > landing; shows "lost" while the link is lost; video on/off is a separate flag
    script.ts            scripted moves: list of commands, await each "ok", abort = land
    h264/                Annex-B NAL splitter, access-unit assembler, keyframe gate
  apps/desktop/          Electron 45: main = dgram transport; renderer = React UI, WebCodecs VideoDecoder -> canvas,
                         Gamepad API, MP4 muxing of raw H.264 (passthrough, real timestamps from first IDR)
  apps/mobile/           Expo SDK 57 dev client + prebuild
    modules/tello-native/  Kotlin: bound sockets, MediaCodec (KEY_LOW_LATENCY) -> SurfaceView, MediaMuxer,
                           PixelCopy snapshot, KeyEvent/MotionEvent gamepad.
                           Swift: sockets, VTDecompressionSession -> display layer, AVAssetWriter passthrough, GameController.
  tools/fake-tello/      Node UDP simulator: answers ok/error, emits state, replays a recorded .h264 on 11111
  fixtures/              real captures (.h264 + state log)
```

Only `packages/tello-core/` (defaults and the transport interface) exists today. Workspaces are `packages/*`, `apps/*`, `tools/*`.

- Video bytes never cross into JS on mobile. Commands and state do, at low rate, through the native module's generic UDP API, so `tello-core` runs unchanged on both platforms.
- The NAL logic exists three times (TS, Kotlin, Swift), all tested against the same fixture capture (golden tests).
- Drone IP and ports are configurable, so the fake drone works on localhost or an emulator.
- Emergency (motors off, the drone drops) needs a 0.5 s hold so a stray tap never triggers it. Land is one tap and always visible.

## Protocol facts

- v1 uses the text SDK (SDK 1.3, regular Tello).
- Bind UDP 8889 (commands; replies may arrive on either port), 8890 (state, `key:val;`, about 10 Hz) and 11111 (raw H.264, 960x720, Annex-B).
- `command` enters SDK mode. `rc a b c d` takes -100..100 per channel and gets no reply.
- 15 s with no command means auto-land. Leave at least 0.1 s between commands. Timeouts: 7 s default, 20 s for takeoff and land.
- The text SDK has no keyframe request; re-send `streamon` when video stalls.
- The binary protocol (photo JPEG, bitrate, keyframe request, throw/palm) cannot be mixed with the text SDK in one session. It is a possible later, separate advanced mode.

## Must-handle

1. Gate decode on SPS + PPS + first IDR.
2. On Android, bind every socket to the Tello `Network` (`WifiNetworkSpecifier`, no INTERNET capability, `Network.bindSocket`).
3. Send rc at a fixed 50 ms. Go neutral when input is older than 250 ms or the link is lost. Keepalive well inside 15 s.
4. `land` and `emergency` jump the command queue. Never blind-retry flight commands.
5. Keep latency low: drop the oldest packets and frames (otherwise 3-4 s lag), 1 MiB socket buffer. Parse state tolerantly; decode replies as bytes (firmware 01.04.92 can send 0xCC).
6. The Tello ignores commands while its takeoff runs (no reply, takeoff ok also dropped): defer land until takeoff ok.
7. While the drone may be airborne, Emergency is always available and a way to land (Land / Land again / deferred land) is available within a few seconds.

## Known risks

- iOS 26 VideoToolbox rejects the Tello SPS (Apple developer forum thread 804948, no fix posted).
- Android 16+ may drop mobile data on a Wi-Fi network with no internet.
- Installing on a real iPhone needs a Mac with a free Apple ID (7-day signing) or a paid Apple developer account.
