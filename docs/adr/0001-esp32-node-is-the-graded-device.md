# ADR 0001: ESP32 node is the graded device

- Status: Accepted
- Date: 2026-11-04
- Decided by: the team

## Context

CS244P grades a device built on the class ESP32 kit. Heimdall has two parts. One is a fixed ESP32 node that publishes a signed barometric reference every 5 s. The other is a demo with a Ryze Tello drone that flies with no GPS: ORB-SLAM3 estimates its pose, YOLOv8 detects people, and both appear on a TAK map. Only the node is built on the kit.

## Decision

The ESP32 node and its data path (server, InfluxDB, Grafana) are the graded device. The Tello demo rides on top and is not graded. All of its code lives in `drone/`, and nothing there is touched until the vertical slice passes (order of work step 5).

## Rejected options

- Grading the drone demo. The Tello is not built on the class kit, so it cannot be the graded device.

## Consequences

- The node and its data path are built first, in steps 2 to 6 of the order of work. The demo waits for step 7.
- Keeping the demo in `drone/` keeps drone, SLAM, and detection code out of the graded node and server code.
