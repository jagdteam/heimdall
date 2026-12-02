# Test plan

Every check we ran on the graded device, how to run it again, and what came out, including what failed. It covers build steps 2 to 6 in `README.md` (Status), then the 72 h run, the dry run, and the failures we found along the way. Numbers come from the team's final report and from the repo; where nobody wrote a result down, the table says so instead of guessing.

## How to read this

- "Automated" checks run from a command and pass or fail on their own. "Bench" checks need the board, and a person reads the result.
- Result words: `CI green` means the last run of that workflow on `main` passed (`gh run list` shows it). `Not recorded` means no result is written anywhere we can point to.
- The ungraded drone demo (`drone/`, `gjallarhorn/`) is listed last in the suites table and is not part of the graded device.

## Automated suites

Run each one from the folder the command says. Docker must be running for the server and infra suites.

| Suite | Command | What it checks | CI workflow | Last result |
|---|---|---|---|---|
| Secret check (`scripts/tests/`) | `for test_file in scripts/tests/test-*.sh; do bash "$test_file"; done`, from the repo root | The secret checker's rules and modes, the git hooks, and which commits the CI scan covers: 62 tests in 4 files | `secret-check.yml` | All 62 `ok` on 2026-12-01, run for this document. CI green on `main` at a986e36 (2026-11-30) |
| Server (`server/tests/`) | `.venv/bin/pytest`, `.venv/bin/ruff check .`, `.venv/bin/ruff format --check .`, from `server/` | Signature check, the seven server checks and their order, store-then-ack, node state, tamper hold, `reset-node`, `clear-tamper`, restart state, gap report, drone altitude and ceiling alert, settings. Some files start their own broker or InfluxDB in Docker | `server.yml`; it fails on any skipped test | CI green on `main` at a986e36 (2026-11-30). Not re-run locally for this document |
| Infra, broker and certs (`infra/tests/test-make-certs.sh`, `test-broker.sh`) | `bash infra/tests/test-make-certs.sh` and `bash infra/tests/test-broker.sh`, from the repo root | Certificates; each login's topic rules; a node cannot publish as another node; wrong or missing password refused; plaintext port closed; oversized and retained messages refused; queued readings survive a broker restart; one login cannot take another's session; the queue holds a 72 h outage of readings | `infra.yml` | CI green on `main` at d13c936 (2026-11-27), the last change under `infra/` or `dashboard/` |
| Infra, stack (`infra/tests/test-stack.sh`) | `bash infra/tests/test-stack.sh` | Broker, InfluxDB and Grafana start together; Grafana refuses anonymous visitors, the default login and sign-up; both listen on loopback only; the bucket keeps 30 days; the server's token can only read and write the bucket; data survives `down` and `up`; placeholder or short passwords stop each service | `infra.yml` | Same as above |
| Infra, dashboard (`infra/tests/test-dashboard.sh`) | `bash infra/tests/test-dashboard.sh` (about 2 minutes) | Each Grafana panel against made-up data: node state colors, stale blanking, gaps break the line, reboot and reset marks, reject and signature tiles, readings received, drift, the ceiling alert, uncorrected altitude | `infra.yml` | Same as above |
| Node host tests (`node/test/`) | `pio test -e native`, from `node/` | 20 test folders of firmware logic run on the laptop: tilt math, tamper detector, arm sequence and record, button, reading body and format, range, skip, flash queue, in-flight rule, JWS, SHA-256, ack check and ack signature, REF OK rule, alarm pattern, banner art | `node.yml`, which also builds the firmware with `pio run -e esp32` | CI green on `main` at b3e9a1a (2026-11-30). Not re-run locally for this document |
| Gjallarhorn (`gjallarhorn/`) | `npm ci`, `npm test`, `npm run typecheck`, from `gjallarhorn/` | Tello commands, session, flight log, video relay, safety guards; 434 tests when the workflow was written | `gjallarhorn.yml` | CI green on `main` at 200e52b (2026-11-21), the last change under `gjallarhorn/` |
| Drone vision (`drone/tests/`) | `.venv/bin/pytest`, then `.venv/bin/ruff check . && .venv/bin/ruff format --check .`, from `drone/` | Video reader, calibration, undistort, people count, recording. Tests make their own video; three need the model and skip without it | None: no workflow runs `drone/` | Not recorded |

Other CI steps in `secret-check.yml`: the secret checker over every file (`scripts/check-no-secrets.sh --tree`) and each new commit, shellcheck 0.11.0 over every shell script, and gitleaks over the full history.

## Checks by build step

The README marks each step done with the date below. A "Done" with no bench record means the step's host tests pass and the step was accepted, but no result was kept.

### Step 2: sensors, arm button, tamper

| Check | How | Result |
|---|---|---|
| Tilt, jolt, tamper and button logic | `pio test -e native` | Automated, see suites |
| BMP280 and MPU-6050 read on the board | Flash, `pio device monitor`; one line every 5 s, indoor pressure about 1000 to 1025 hPa | Not recorded |
| Arm, re-arm, disarm, tamper by tilt over 5 degrees for 0.5 s, jolt over 0.5 g, saved state survives a reboot | Bench, with the button on D32 (`node/README.md`, Arm, disarm, tamper) | Passed 2026-11-12 on the board (PR #16): arm, re-arm twice with no tamper between, a 3 s disarm while armed with no tamper, a real tilt tripped tamper, tamper survived an EN reset, no error at boot. The jolt was not checked on its own. |

### Step 3: Wi-Fi, clock and MQTT over TLS

| Check | How | Result |
|---|---|---|
| Broker refuses wrong login, plaintext, wrong topics | `bash infra/tests/test-broker.sh` | Automated, see suites |
| Node sets its clock, joins Wi-Fi, publishes a reading at QoS 1 over TLS; server receives it | Bench, node to a Mosquitto broker | Passed 2026-11-13 |
| Node refuses a broker it has not checked | Build with `HEIMDALL_CA_FILE` pointing at another CA (the wrong-CA test, `node/README.md`) | Not recorded |

### Step 4: signing

| Check | How | Result |
|---|---|---|
| Chip locked, slot 0 key made, test signature verifies on the ESP32 and on the laptop | `node/provision/` steps 1 to 6; `python node/provision/verify.py keys/node-01.pub <JWS line>` | Config zone locked 2026-11-13 16:18, data zone 16:22 (`node/README.md`) |
| Server accepts a signed reading, drops one with a changed character | Bench; server `.venv/bin/python -m heimdall_server` | Passed 2026-11-14: the changed reading was dropped as `bad_signature` |
| JWS and signature code | `pio test -e native` (`test_jws`) and `server/tests/test_signed_messages.py` | Automated |
| Signing time | Serial log | 99 to 102 ms (2026-11-14) |

### Step 5: vertical slice

| Check | How | Result |
|---|---|---|
| Reading to InfluxDB to Grafana | Run the stack and server (`docs/runbook.md`) | Ran end to end on the bench 2026-11-16 |
| Same path without hardware | Stand-in node: `.venv/bin/python -m tests.stand_in_node` from `server/`; expect three `accepted`, one `duplicate`, one `bad_signature` | Not recorded for a date; covered by `server/tests/test_stand_in_node.py` |
| Signed ack lights the green LED and shows REF OK; any other state shows its name; no ack shows `NO ACK` | Bench | Merged 2026-11-19; ack check on the board took 136 to 139 ms (2026-11-16) |
| Tamper alarm: orange LED, buzzer for 30 s | Bench | Merged 2026-11-19 |
| Drone altitude and ceiling alert | `server/tests/test_altitude.py`, dashboard tests, and `--replay-flight` on recorded flights (`server/README.md`) | Automated. Replay flights 6 and 14 are in `server/README.md` |

### Step 6: buffering, reconnect, watchdog, power, 72 h

| Check | How | Result |
|---|---|---|
| Flash queue rules | `pio test -e native` (`test_reading_queue`, `test_inflight`) | Automated |
| Broker holds readings for an offline server | `test-broker.sh`; `server/tests/test_subscriber_acks.py` | Automated |
| Server stopped 10 s, readings sent meanwhile are kept | Dry run, below | Passed 2026-11-30 |
| Wi-Fi rejoin after a drop | Bench | Not run as a bench test: the planned 10 min Wi-Fi-off test (HMDL-37) was not done before the 72 h run. Seen in use on 2026-12-01: Gusion left the hotspot for about an hour, so the node could not reach the broker; when Gusion came back, the node reconnected, sent its queued readings oldest first at about one a second, then went back to live readings. |
| Watchdog reboots a hung loop | Flash `env:esp32_hangtest`, type `HANG`, expect `BOOT: reset reason task_wdt` about 15 s later | Not run. The 15 s watchdog has been in the firmware since #48, but the `HANG` bench test was not done before the 72 h run, so it is untested on the board. |
| Power draw | Predicted about 80 mA (`docs/power-budget.md`) | Rough phone-based reading about 70 mA at 5 V. No USB meter was available, so there is no accurate measurement |
| 72 h run | Below | Done 2026-11-23 |

## The 72 h run

Window: Fri 2026-11-20 1:55:02 PM PT (21:55:02Z) to Mon 2026-11-23 1:55:02 PM PT. Setup: broker, server, InfluxDB and Grafana on Gusion (Johnny's Windows laptop); the server under `server/run-forever.sh`; the node powered from Gusion's USB, for steady power as the course asks. The 10,000 mAh power bank was not used for the run, so the bank's low-draw cut-off was never tested.

| Measure | Result |
|---|---|
| Readings received | 51,812 of 51,840 expected (99.95%) |
| Uptime | 100.00%: no gap over 15 s |
| Node reboots | 0 (boot stayed 127) |
| Server restarts | 0 |
| Duplicates dropped | 19 (QoS 1 resends, normal) |
| Other rejects | None; the dashboard's Rejected messages tile reads 0 |

The 28 readings short, found with `heimdall_server gap-report`:

| Part | Count | What happened |
|---|---|---|
| Single readings missed by `seq` | 7 | At 2026-11-21 07:01:11Z, 11-21 20:16:42Z, 11-22 03:47:54Z, 11-22 21:09:57Z, 11-23 01:34:34Z, 11-23 07:26:38Z and 11-23 09:31:12Z. Each is one `seq N missed (1 reading)` line in the server log between two readings acked `ok` 10 s apart, with no broker drop, reconnect or resend around it: the node used the number but never sent a message. It does that when a sensor read is skipped or the chip does not sign (`sendReading` in `node/src/main.cpp`), and prints which only over serial, which was not saved. The 11-22 03:47:54Z one came as the board fell off the desk. Fix for the next long run: save the node's serial output on the server machine. |
| Never sent: the node's 5 s timer ran slow | 21 | `seq` ran from 273 to 52,091, so 51,819 were sent. The node starts each 5 s wait from when the last reading actually ran (`lastReadingMs = now` in `showReadingIfDue`), not from when it was due, so the loop's small delay before each reading carries into the next. Readings came about 2 ms late each (5.002 s apart on average), which adds up to about 105 s, or 21 readings, in 72 h. Fix: move the due time forward by exactly 5 s each time (`lastReadingMs += kReadingIntervalMs`). |

Also during the run: node-01 was in tamper from Sat 2026-11-21 7:48 PM to Sun 11-22 10:25 AM PT, after the board fell off the desk (9 degrees of tilt at `seq` 21780). It kept sending. The server running then was commit 9c32e67, before the tamper hold (HMDL-63) existed.

Evidence: the `gap-report` output and `gaps-72h.csv` (every gap, one row each), and an InfluxDB backup on Gusion at `~/heimdall-backups/backup-72h-20261123`. The gap report command is in `docs/runbook.md`.

## Dry run and checkoff

On `main`, 2026-11-30:

| Step | Result |
|---|---|
| Server stopped for 10 s; two readings sent meanwhile | Both accepted after the restart; none lost |
| A forged reading sent | Dropped as `bad_signature`; the next ack said `rejecting` |
| The node tilted | The ack said `tamper` |

The graded checkoff passed on 2026-12-01.

## Failures found

Details, causes and fixes for the first seven are in `docs/issue-log.md`.

| Found | What failed | Resolved |
|---|---|---|
| 2026-11-14 | Any broker login could take over the server's session (HMDL-62) | PR #33: each session is named after its login |
| 2026-11-16 | A restart forgot each node's recent drops and newest reading (HMDL-60) | 2026-11-23 |
| 2026-11-18 | The first dashboard test queried Grafana before it had loaded (HMDL-79) | 2026-11-21, PR #50 |
| 2026-11-21 | The gap report missed single missed readings and quick reboots (HMDL-76) | 2026-11-21, in PR #44 |
| 2026-11-21 | Reject tiles counted harmless duplicate resends (HMDL-80) | 2026-11-21, PR #51 |
| 2026-11-23 | A late ceiling-alert check failed one test run (HMDL-87) | 2026-11-23 |
| 2026-11-23 | A button press after a tamper turned the node `ok` again (HMDL-63) | 2026-11-23: the server holds tamper until `clear-tamper` |

Found on the bench (from `node/README.md`):

| Found | What failed | State |
|---|---|---|
| 2026-11-13 | The ESP32's TLS library ignores IP addresses in a certificate, so connecting to the broker by IP failed | Connect by DNS name: `MQTT_HOST` is the broker's `.local` name |
| 2026-11-13 | On a phone hotspot set to mixed WPA2/WPA3 the node often failed to join (reasons 39 and 49) and never recovered | Use WPA2-Personal on 2.4 GHz |
| 2026-11-16 | The first MPU-6050 read after a chip command was wrong (Z about 3.3 instead of 8.2 m/s^2, 12 of 12 times) and tripped tamper on every signed reading | The node throws that read away. The cause on the shared I2C bus is not known |

## Not tested

- The 10,000 mAh bank for 72 h, and its low-draw cut-off (HMDL-38 needed a USB meter).
- An accurate current measurement.
- The drone's live video delay (it must stay under 0.3 s) and the people count on 10 real clips (`drone/README.md`): [Team: the result of the 10-clip check, if you ran it].
- Ungraded drone flights are outside this plan.
