# Tello binary probe

A small read-only Node.js tool that talks to a regular Tello over its **binary** UDP protocol (not the text SDK) and records the downward-vision data: MVO position and velocity, the `down_visual` flag, light strength, height and IMU. It exists to answer one question on a real drone: is this data available?

Protocol source: `private/projects/gjallarhorn/notes/binary-protocol-spec.md`. Where that spec says "unconfirmed", the probe logs the raw bytes next to the decoded value. MVO position is labelled `pos_a`, `pos_b`, `pos_c` (byte order) because the axis order is disputed between sources and the units are unconfirmed.

## SAFETY

The probe is read-only. After the connect handshake it sends only:

- a **neutral stick heartbeat** (all four axes centred, id `0x50`, every 50 ms), and
- **log header acks** (id `0x1050`).

It never sends a flight command: no takeoff (`0x54`), land (`0x55`), flip/throw (`0x5c`, `0x5d`) or anything else. The send path refuses any id outside the allow-list `{0x50, 0x1050}`, and a test checks every datagram the fake drone receives. `--no-sticks` turns the heartbeat off too.

## Run it on the drone

1. **Power-cycle the drone.** Do NOT connect Gjallarhorn first: once the text SDK `command` has been sent, the drone stops answering this protocol until a restart.
2. Join the `TELLO-xxxx` Wi-Fi network.
3. `npm start -w @gjallarhorn/tello-binary-probe`
4. **Slide test:** hold the drone about 50 cm above a patterned floor in good light. Slide it slowly 1 m sideways, then 1 m forward. Watch `pos_a`, `pos_b`, `pos_c` and `down_visual`.
5. Press Ctrl+C. The probe prints a summary (packet counts, MVO range per component). Send the log file path (printed at start, under `tools/tello-binary-probe/logs/`) to Johnny.

## Flags

| Flag | Meaning |
|---|---|
| `--ip <addr>` | drone address (default 192.168.10.1) |
| `--local-port <n>` | local UDP port (default 8800) |
| `--drone-port <n>` | drone UDP port (default 8889; for testing against the fake) |
| `--no-sticks` | do not send the stick heartbeat |
| `--log-ack-type 0x50\|0x70` | type byte for the log header ack (default 0x50). If no log data follows within 3 s, the probe retries once with the other value and prints which one worked |
| `--log <file>` | JSON-lines log file (default `logs/probe-YYYYMMDD-HHMMSS.jsonl`, git-ignored) |

## Tests

`npm test -w @gjallarhorn/tello-binary-probe`. The probe tests run against `src/fake-binary-drone.ts` on 127.0.0.1 with free ports; nothing is sent to the real drone address.
