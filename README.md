# heimdall

Heimdall helps a drone know how high it is indoors, where GPS doesn't work. A small sensor node sits at the edge of the flight area and reports a trusted air-pressure reading, which the drone's own reading is compared against. Every reading is signed, so the server can prove it came from our node, and a dashboard shows the live values and their history.

The node and its dashboard are our CS244P IoT project at UC Irvine. A drone mapping demo builds on top of it.

## How it works

- An ESP32 node reads air pressure and temperature every 5 seconds, and watches for being bumped or moved.
- A secure chip on the node (ATECC608A) signs each reading, and the node sends it over encrypted MQTT.
- A server checks every signature, drops anything unsigned, works out the drone's altitude, and stores the data for a Grafana dashboard.
- The ungraded drone demo shows the drone and people on a shared map (TAK). Its code lives in `drone/` and its map server in `infra/`.

## Status

The server side has done its part of steps 3 and 4 and is in step 5: the broker, InfluxDB, and Grafana run in Docker, and the server checks every reading's signature, stores the outcome, and only then confirms it to the broker. The dashboard, the server's ack, and the drone altitude are in review. The node side is in step 2: it reads the BMP280 and MPU-6050 and shows them on its OLED, with the arm button and tamper flag in review. Until the node signs its readings (step 4), a stand-in node sends them in its place (Running it).

The order of work, which the folder guides refer to by number:

1. Repo scaffold, example config files, secret check, ADRs 0001 to 0004.
2. The node reads the BMP280 (pressure, temperature) and prints it over serial, then the MPU-6050 (tilt), with the arm button and a tamper flag that stays set until re-armed, saved in flash so it survives a reboot.
3. The node sets its clock with NTP, keeps a boot counter in flash, and publishes the reading from `docs/data-schema.md`, unsigned, to a local Mosquitto broker; the server subscribes and prints it.
4. The node signs every reading with the ATECC608A (ECDSA P-256); the server verifies it and drops and counts unsigned messages.
5. The server writes to InfluxDB, Grafana shows one live value and one history graph, and the node's OLED and LEDs show the server's ack. The server also works out the drone's altitude and raises an alert when it nears the ceiling, using readings replayed from recorded flights of the demo's Tello drone, and the node sounds its tamper alarm. This is the vertical slice: one real reading from the node to the dashboard.
6. Flash buffering, reconnect, watchdog, and a power measurement, then a 72 h run on a 10,000 mAh power bank.
7. The drone demo. Its vision work in `drone/` starts once the Progress Report is in (2026-11-13); the drone pilot work and the rest of the demo start once the full vertical slice runs end to end on our own bench from a fresh clone (decision 0011 in the team brain). Gjallarhorn's video recording and relay (HMDL-45) may be built and tested before that on the ground, with the Tello on the table and never taking off; any takeoff still waits for the slice (decision 0020 in the team brain).

Deadlines: the 72 h run done by 2026-11-23; the handoff package in this repo by 2026-12-11.

## Layout

| Folder | Holds | Filled in |
|---|---|---|
| `node/` | ESP32 firmware (PlatformIO, Arduino framework); `include/secrets.example.h` is the credentials template | Steps 2 to 6 |
| `server/` | Python service: MQTT subscriber, signature check, InfluxDB writer | Steps 3 to 5 |
| `dashboard/` | Grafana dashboard exports (JSON) | Steps 5 and 6 |
| `infra/` | Docker Compose for Mosquitto, InfluxDB, Grafana, and the TAK server | Steps 3, 5, and 7 |
| `drone/` | The ungraded Tello demo | Step 7 |
| `gjallarhorn/` | Gjallarhorn, the desktop app (Electron, TypeScript) that flies the Tello from a laptop; the drone demo's only connection to the drone | Merged with its history (HMDL-14) |
| `docs/adr/` | Architecture decision records | Step 1, then one per new decision |
| `scripts/` | The secret check and its tests | Step 1 |
| `.githooks/` | pre-commit and pre-push hooks that run the secret check | Step 1 |
| `.github/` | CI workflow for the secret check, pull request template | Step 1 |

Each of the first eight folders has a README.md that says what goes there.

## Setup

You need git and bash (on Windows, the bash that comes with Git for Windows). The repo is private; ask giuseppi to add your GitHub account.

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

   Leave `NODE_PUBLIC_KEY_PATH` in `.env` as it is for now. The node's public key file is exported from the ATECC608A in step 4, which adds the procedure; until then, the stand-in node brings its own (Running it).

4. Run every test file. Each test prints `ok <test name>` when it passes, or `FAIL <test name>` and the reason when it does not:

   ```
   for test_file in scripts/tests/test-*.sh; do bash "$test_file"; done
   ```

## Running it

Everything but the node runs on one team machine. In order:

1. The broker, InfluxDB, and Grafana, in Docker: `infra/README.md` (Start it).
2. The server, next to them: `server/README.md` (Set up, Configure, Run).
3. The node: `node/README.md` builds and flashes its firmware. It does not send readings yet, so until it signs them (step 4), the stand-in node in `server/README.md` (Try it without the node) sends signed readings as `node-01` in its place.

Grafana, at `http://localhost:3000` on that machine, then shows what the server stored. Each guide also says how to run its own tests.

## Docs

- Decisions and why they were made: `docs/adr/`.
- The bill of materials, test plan, runbook, data schema, and power budget are added to `docs/` in the steps that produce them.
- How to work on the repo (branches, commits, code standards, secrets): `CONTRIBUTING.md`.

## Team

CS244P Internet of Things, UC Irvine, Fall 2026, Lab Group 16: Giuseppi Pelayo, Andrew Espinosa, Johnny Fok.
