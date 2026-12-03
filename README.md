# heimdall

Heimdall helps a drone know how high it is indoors, where GPS doesn't work. A small sensor node sits at the edge of the flight area and reports a trusted air-pressure reading, which the drone's own reading is compared against. Every reading is signed, so the server can prove it came from our node, and a dashboard shows the live values and their history.

The node, its server, and its dashboard are our CS244P IoT project at UC Irvine. A drone mapping demo builds on top of it and is not graded.

## How it works

![Block diagram: the node signs each reading and sends it over Wi-Fi with MQTT over TLS to the broker on the team machine; the server checks it, stores it in InfluxDB for Grafana, and sends the node a signed ack.](docs/diagrams/block-diagram.png)

`docs/diagrams/draw_block_diagram.py` draws this picture; redraw it when the system changes.

- An ESP32 node reads air pressure and temperature every 5 seconds, and watches for being bumped or moved. If it is, it raises a tamper flag that stays set until someone re-arms it.
- A secure chip on the node (ATECC608A) signs each reading with a key that never leaves the chip, and the node sends it over encrypted MQTT.
- A server checks every signature and drops anything unsigned, changed, replayed, or out of order. It stores each reading in InfluxDB, and only then confirms it to the broker, so nothing is lost if the server or database is down.
- The server sends the node a signed ack. The node lights its green LED and shows REF OK only while the server says its readings are good.
- Grafana shows the live values and their history. The server also works out the drone's altitude from the two pressures.
- The ungraded drone demo lives in `drone/` (vision) and `gjallarhorn/` (the app that flies the drone).

## Status

As of 2026-12-03:

| Step | What | State |
|---|---|---|
| 1 | Repo scaffold, example config, secret check, first decision records | Done |
| 2 | Node reads pressure, temperature, and tilt; arm button and tamper flag saved in flash | Done |
| 3 | Node sets its clock and publishes each reading to the broker over TLS; server receives it | Done (bench test 2026-11-13) |
| 4 | ATECC608A signs every reading; server verifies it and drops anything unsigned | Done (bench test 2026-11-14) |
| 5 | Vertical slice: InfluxDB, Grafana, signed ack on the node's OLED and LED, tamper alarm, drone altitude | Done (ran end to end on the bench 2026-11-16; ack display and tamper alarm merged 2026-11-19; the server holds a tamper until an operator clears it, merged 2026-11-30) |
| 6 | Flash buffering during outages, reconnect, watchdog, power measurement, then a 72 h run | Done. Buffering, reconnect, and watchdog merged 2026-11-20. The 72 h run went from 2026-11-20 to 2026-11-23 at 1:55 PM PT, with the node powered from the server machine's USB for steady power as the course asks: 51,812 of 51,840 readings (99.95%), uptime 100.00%, 0 reboots, 0 server restarts. Power draw about 70 mA at 5 V, from a rough check on a phone's battery (no USB meter) |
| 7 | Drone demo (ungraded): video relay and recording, people count, map | Video relay and recording and the people count merged 2026-11-21; camera calibration merged 2026-11-24. In open pull requests, not merged: the room map (#74), the people count, true height and node state on the live video (#71), hover hold (#66 to #68), live drone height (#62, #69), and depth and keep-out (#75). Home mode, which flies back to the node by its blinking LEDs, stays on its branch, since it needs the node |

The graded checkoff passed on 2026-12-01. The node went back to the course staff after it, so without it the server side runs with the stand-in node (`server/README.md`, Try it without the node).

Each folder's guide refers to these steps by number. Deadline: the handoff package in this repo by 2026-12-11.

## For reviewers

Start with "How it works" above, then `docs/data-schema.md`, which defines every message and every check. The security-relevant parts:

| What | Where |
|---|---|
| Message formats, signatures, and the server's checks | `docs/data-schema.md` |
| The same, as JSON Schemas and signed test files the server's tests check | `contracts/v1/` |
| Why we chose what we did | `docs/adr/` (index in its README) |
| Threats, what stops each, and the risks we accept | `docs/threat-model.md` |
| Node signing in the ATECC608A | `node/src/reading_signer.cpp`, `node/lib/jws/`; how the chip is locked: `node/provision/` |
| Server signature check and reading rules | `server/src/heimdall_server/jws.py`, `checks.py`, `pipeline.py` |
| Signed ack back to the node | `server/src/heimdall_server/acks.py` |
| Broker logins, topic rules, and TLS | `infra/mosquitto/mosquitto.conf`, `infra/mosquitto/acl`, `infra/make-certs.sh` |
| Keeping secrets out of the repo | `CONTRIBUTING.md` (Secrets), `scripts/check-no-secrets.sh`, `.githooks/` |
| Public keys (no private keys are ever committed) | `keys/` |
| Bugs we found and how we fixed them | `docs/issue-log.md` |

You can run the whole server side without our hardware: the stand-in node in `server/README.md` (Try it without the node) sends signed readings as our node would.

## Layout

| Folder | Holds |
|---|---|
| `node/` | ESP32 firmware (PlatformIO, Arduino framework); `include/secrets.example.h` is the credentials template |
| `server/` | Python service: MQTT subscriber, signature check, InfluxDB writer, signed acks, drone altitude |
| `dashboard/` | Grafana dashboard exports (JSON) |
| `infra/` | Docker Compose for the Mosquitto broker, InfluxDB, and Grafana, and the script that makes the TLS certificates |
| `docs/` | Data schema, decision records (`docs/adr/`), the block diagram (`docs/diagrams/`), threat model, test plan, runbook, bill of materials, power budget, issue log |
| `keys/` | The node's and the server's public keys |
| `contracts/` | The data schema's machine-checked copy: JSON Schemas, signed test messages, and at least one broken message per server check (`contracts/v1/README.md`) |
| `drone/` | The ungraded drone demo's vision code |
| `gjallarhorn/` | Gjallarhorn, the desktop app (Electron, TypeScript) that flies the Tello from a laptop; the only code that talks to the drone |
| `scripts/` | The secret check and its tests |
| `.githooks/` | pre-commit and pre-push hooks that run the secret check |
| `.github/` | CI (the secret check, server, broker, and Gjallarhorn tests) and the pull request template |

`node/`, `server/`, `dashboard/`, `infra/`, `drone/`, `gjallarhorn/`, `docs/adr/`, and `scripts/` each have a README.md that says what is there and how to run it.

## Setup

You need git and bash (on Windows, the bash that comes with Git for Windows).

1. Clone the repo and enter it:

   ```
   git clone https://github.com/jagdteam/heimdall.git
   cd heimdall
   ```

2. Turn on the git hooks, once per clone. They run the secret check before every commit and every push:

   ```
   git config core.hooksPath .githooks
   ```

3. Copy the two example files and put your real values in the copies. Git ignores both copies, so they are never committed:

   ```
   cp .env.example .env
   cp node/include/secrets.example.h node/include/secrets.h
   ```

   `NODE_PUBLIC_KEY_PATH` in `.env` already points at our node's public key, `keys/node-01.pub`. The stand-in node brings its own keys, so it needs no change either (Running it).

4. Run every test file. Each test prints `ok <test name>` when it passes, or `FAIL <test name>` and the reason when it does not:

   ```
   for test_file in scripts/tests/test-*.sh; do bash "$test_file"; done
   ```

## Running it

Everything but the node runs on one team machine. In order:

1. The broker, InfluxDB, and Grafana, in Docker: `infra/README.md` (Start it).
2. The server, next to them: `server/README.md` (Set up, Configure, Run).
3. The node: `node/README.md` builds and flashes its firmware, then it sends a signed reading every 5 s. Without our board, the stand-in node in `server/README.md` (Try it without the node) sends signed readings as `node-01` in its place.

Grafana, at `http://localhost:3000` on that machine, then shows what the server stored. Each guide also says how to run its own tests.

## Handoff package

Everything a new team needs to run, check, and rebuild Heimdall is in this repo:

| What | Where |
|---|---|
| Setup and how to run it | This README (Setup, Running it), then each folder's README |
| How the parts fit together | This README (How it works) and `docs/diagrams/block-diagram.png` |
| Every message and check | `docs/data-schema.md`, with its machine-checked copy in `contracts/v1/` |
| Decisions and why they were made | `docs/adr/` (index in its README) |
| What we protect, the threats, and the risks we accept | `docs/threat-model.md` |
| Every check, how to run it, its result, and what was never tested | `docs/test-plan.md` |
| Start and stop the stack, flash and arm the node, reset it after a flash erase, clear a tamper, back up InfluxDB, and what to do in each node state | `docs/runbook.md` |
| Every part, with its quantity and source | `docs/bom.md` |
| How long the node runs on its power bank | `docs/power-budget.md` |
| Significant bugs and their fixes | `docs/issue-log.md` |
| How to work on the repo (branches, commits, code standards, secrets) | `CONTRIBUTING.md` |

## Team

CS244P Internet of Things, UC Irvine, Fall 2026, Lab Group 16: Giuseppi Pelayo, Andrew Espinosa, Johnny Fok.
