# ADR 0008: Drone altitude and the ceiling alert are built in step 5, on recorded flights

- Status: Accepted
- Date: 2026-11-10
- Decided by: giuseppi

## Context

The graded system promises the server's drone altitude (the drone's height change minus the room's pressure drift from the node), the ceiling alert with Grafana's "Drone altitude vs ceiling" panel, and the node's tamper alarm, but no step of the order of work built them. Live drone state was planned for step 7, the ungraded demo, so the graded panel would have depended on the demo. The Tello reports no pressure: its state has `baro` in metres, `h` in centimetres from takeoff and `tof` in centimetres to the floor. Gjallarhorn's logs hold those packets from 17 real flights.

## Decision

- Step 5, server: work out the drone altitude and raise the ceiling alert from drone state replayed from Gjallarhorn flight logs, and show it against the ceiling in Grafana. The correction works on altitude changes, since the Tello reports metres, not hPa.
- Step 7 only swaps the replay for Gjallarhorn's live signed drone state and sends the results to the laptop.
- Step 5, node: the tamper alarm, with the passive buzzer on D27 and an LED.

## Rejected options

- Altitude and the alert in step 7: the graded panel would depend on the ungraded demo.
- Step 6 with replayed logs: more work stacked on the 72 h run.
- A made-up drone reading: the logs carry the Tello's real drift and noise.
- The tamper alarm in step 2: step 2 was under way, and the LED is picked with the other local signals in step 5.

## Consequences

- `--replay-flight` (`server/README.md`, Replay a recorded flight) is how the graded system shows drone altitude. Live drone state is #62 and #69, not merged.
- Flight logs and recordings stay out of git.
