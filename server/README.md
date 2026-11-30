# server

Python 3.11+ service that receives the node's readings from the MQTT broker. It gets its own virtualenv and `pyproject.toml`, and Ruff lints and formats it. Settings and credentials come from `.env` at the repo root; `.env.example` lists every key.

Filled in by step:

- Step 3: subscribe to the broker and print each message; `pyproject.toml` and `tests/` are added.
- Step 4: verify every signature against the node's public key (`NODE_PUBLIC_KEY_PATH` in `.env`); drop and count messages without a valid signature.
- Step 5: write the readings to InfluxDB; work out each node's state and send it in a signed ack; compute drone altitude (drone barometer minus node reference, as in `docs/data-schema.md`) and raise the ceiling alert, using drone readings replayed from recorded Tello flights (part of the vertical slice).
- Step 7: take the drone's live, signed state instead of the replayed readings, and send node state, corrected height, and the ceiling alert to the drone laptop.

Host-side logic such as the signature check and the altitude math is tested off the device, in `tests/`.

## Set up

Once per clone, from this folder, make the virtualenv with Python 3.11 or newer (`python3 --version`) and install the server with its development tools:

```
python3 -m venv .venv
.venv/bin/pip install -c constraints.txt -e ".[dev]"
```

`-c constraints.txt` installs the exact versions committed in `constraints.txt`, the same ones CI installs, so two installs a month apart get the same packages. `pyproject.toml` keeps the ranges each dependency may move within.

## Update the pinned versions

`constraints.txt` is made from `pyproject.toml` by [uv](https://docs.astral.sh/uv/). Update it after changing a dependency in `pyproject.toml`, or to take newer versions within its ranges, from this folder:

```
uv pip compile pyproject.toml --extra dev --universal --python-version 3.11 --upgrade -o constraints.txt
.venv/bin/pip install -c constraints.txt -e ".[dev]"
```

`--upgrade` takes the newest version of every package within the ranges; leave it out to keep every current pin and add only what is new. `--universal` writes one file for every operating system, and `--python-version 3.11` picks versions that work on the oldest Python the server allows. Run the tests (Test and lint), then commit `constraints.txt` with the change. CI fails if any installed package is missing from it.

## Configure

The server reads `.env` at the repo root. It needs these keys, and refuses to start while any is empty or still the `.env.example` placeholder. It always logs in as `server`, the only login the broker's access rules give the readings to.

| Key | Value |
|---|---|
| `MQTT_HOST` | The broker's machine: `localhost` when it runs on this one |
| `MQTT_PORT` | `8883` |
| `MQTT_PASSWORD` | The same value the broker's machine has in its `.env`: letters and digits only |
| `MQTT_CA_FILE` | `infra/certs/ca.crt`, copied from the broker's machine when it is another one |
| `NODE_PUBLIC_KEY_PATH` | `keys/node-01.pub`, the node's public key, exported from its chip in step 4 and named after the node; until then, see Try it without the node |
| `SERVER_PRIVATE_KEY_PATH` | `keys/server.pem`, the server's own private key, which signs every ack (see Make the server's key) |

The server also needs the InfluxDB keys, refused the same way. The `reset-node` and `gap-report` commands below need only these, and `clear-tamper` these and `NODE_PUBLIC_KEY_PATH`:

| Key | Value |
|---|---|
| `INFLUXDB_URL` | `http://localhost:8086`: InfluxDB listens on this machine's loopback only, so the server runs next to it |
| `INFLUXDB_TOKEN` | The server's token, which can read and write the bucket and nothing else, made with the command in `infra/README.md` (step 4) |
| `INFLUXDB_ORG` | `heimdall` |
| `INFLUXDB_BUCKET` | `heimdall` |

The live drone state and replaying a flight (both below) also need:

| Key | Value |
|---|---|
| `DRONE_PUBLIC_KEY_PATH` | Live drone state only: `keys/tello-01.pub`, the drone laptop's public key, named after the drone. Empty (the `.env.example` value) means the server takes no live drone state |
| `CEILING_M` | The room's ceiling in metres above the takeoff point: measure it |
| `CEILING_ALERT_MARGIN_M` | `0.5`: the ceiling alert is on while the drone is closer to the ceiling than this |

## Run

Start the broker and InfluxDB first (`infra/README.md`), then from this folder:

```
.venv/bin/python -m heimdall_server
```

Every reading goes through the seven checks in `docs/data-schema.md` (Server checks), in order: `unknown_id`, `malformed`, `bad_signature`, `bad_body`, `duplicate`, `replay`, `bad_time`. One that passes is stored in InfluxDB, then prints as one line:

```
accepted node-01 boot 3 seq 51204 at 2026-11-09T08:19:05.678+00:00 p_hpa 1009.842 temp_c 21.63 tilt_deg 0.2 armed true tamper false, acked ok
```

Each accepted reading gets one ack on `heimdall/v1/node/<node>/ack` (QoS 0, not retained), signed with the server's key, carrying the node's state worked out right after that reading (`docs/data-schema.md`, Ack and Node state). The node shows REF OK only while it holds a valid ack with state `ok`. A dropped message gets no ack.

One that fails is dropped, stored as a `node_reject` point, and logged with the first check it failed, why, and how many of those its node has had since the server started. A `duplicate` logs at INFO, since the broker sends a reading again after a lost confirmation:

```
server: WARNING dropped a message from node-01: bad_signature (the signature does not verify; 1 bad_signature from it so far)
```

A message on the topic of a node with no key counts against `unknown`. Every 5 s the server works out each node's state, the first of these that matches: `rejecting` (a message on its topic dropped in the last 60 s, except a `duplicate`), `tamper`, `stale` (newest reading more than 15 s old, or none since the node's latest reset), `unarmed`, `ok`. At start, before its first state, the server reads each node's newest reading and newest drop that counts back from InfluxDB, so a restart neither ends a node's 60 s of `rejecting` nor turns it `stale`. A node that has said `tamper` stays `tamper`, even after a re-arm or a restart, until an operator clears it (Clear a held tamper, below). It stores each state as a `node_state` point, with `age_s`, the age of the node's newest reading, left out when it has none, and logs each node's first state and every change, such as `server: INFO node-01 state: ok`. If InfluxDB cannot take a state, that is logged and the next one goes 5 s later. Nothing in a message reaches the terminal unescaped: anything that is not plain printable text shows as `\xNN`. Log lines go to stderr and start with `server:`. Stop it with Ctrl-C.

Readings that arrive while the server is stopped are kept by the broker and checked when it starts again, once it has run at least once. When the connection drops, it logs each failed reconnect and keeps trying. It stops with an error, rather than retrying, when the broker refuses its password, when the broker's certificate does not check out against `MQTT_CA_FILE` (at start or on a reconnect), or when another copy of the server logs in: run one server per broker. Use `--env-file PATH` to read another env file.

## Try it without the node

Without our board, or before a fresh clone has a server private key (Make the server's key), the stand-in node, `tests/stand_in_node.py`, sends signed readings as `node-01` instead, so the broker, the server, InfluxDB, and Grafana can be tried end to end with no hardware. It reads `MQTT_HOST`, `MQTT_PORT`, `MQTT_CA_FILE`, and `MQTT_NODE_01_PASSWORD` from the same `.env`.

1. Start the broker and InfluxDB (`infra/README.md`), then from this folder:

   ```
   .venv/bin/python -m tests.stand_in_node
   ```

   It saves a throwaway node public key and a throwaway server private key in a new temporary folder and prints the command that starts the server with them: `NODE_PUBLIC_KEY_PATH=<node key> SERVER_PRIVATE_KEY_PATH=<server key> .venv/bin/python -m heimdall_server`. A variable set on the command line wins over `.env`, so `.env` stays as it is, and `keys/server.pub` is never touched. The server key is a throwaway even where the real one exists, so the real node refuses the acks it signs and a stand-in run can never light its green LED.

2. Run that command in a second terminal, in this folder. Once the server logs `subscribed to heimdall/v1/node/+/reading`, press Enter in the first.

   Turn the real node off first. The broker allows one connection per login, so the stand-in and the board, both logging in as `node-01`, would push each other off.

3. The stand-in sends three readings 5 s apart, the last one again, and a copy of the first with its pressure changed, and prints what the server should do with each. The server prints the three as `accepted`, drops the resend as `duplicate` and the changed copy as `bad_signature`, and stores all five outcomes in InfluxDB, where Grafana shows them.

The keys work only for that run: the stand-in makes new ones each time, so start the server again with the new keys on each run. Its readings are stored as `node-01`'s, and its boot number is the time it started in seconds, higher than any real boot. So before the real node sends to the same InfluxDB, record a reset (Reset a node after a flash erase, below) with `--reason "stand-in run"`, or the server drops the node's readings as `replay`.

## How readings are stored (step 5)

`src/heimdall_server/pipeline.py` handles each reading, one at a time in the order the broker sent them:

1. The checks in `docs/data-schema.md` (Server checks) accept or drop it, given where its node left off.
2. The server stores what they decided: a `node_reading` point for an accepted reading, or a `node_reject` point with the reason for a dropped one.
3. Only then does it send the node its signed ack, for an accepted reading, and confirm the reading to the broker (decision 0016 in the team brain).

Where each node left off is read back from InfluxDB on its first message after the server starts, then kept in memory.

While InfluxDB is down, the server logs each failure, ending `trying again in 5 s`, and tries the same reading again every 5 seconds. The readings behind it wait, the broker sending at most 20 ahead of the one being stored, so none is lost or stored out of order, even if the server is stopped meanwhile: the broker sends every reading not yet confirmed again when the server is back. After a reconnect, a copy of a reading the server already handled is confirmed without being checked again; after a restart, one that was in fact stored is dropped as `duplicate`. No reading is accepted meanwhile, so after 15 s the node is stale and the drone falls back to its uncorrected height.

## Why is a node stale

A node is `stale` once its newest accepted reading is more than 15 s old (`docs/data-schema.md`, Node state). Find which case it is:

| What you see | What it means | Look next at |
|---|---|---|
| `node-01 boot 3: seq 11 to 13 missed (3 readings)` in the server log | The node skipped readings it could not take, such as with a BMP280 wire loose (decision 0017), or the server dropped them, which it logs as below | The node's serial log, where each skip is one `ERROR:` line naming the field and why, and its OLED |
| `node-01 started boot 4 (was boot 3, last seq 10)` in the server log | The node rebooted | The node's serial log from its start |
| Readings arriving late, with no gap in `seq` | The node lost Wi-Fi or the broker and is sending what it buffered | The broker log (`infra/README.md`) for `node-01` disconnecting and connecting again |
| Nothing at all, and the broker log shows `node-01` disconnected | The node is off or cannot connect | The node's power, Wi-Fi, and serial log |
| `dropped a message from node-01: <reason>` in the server log, and `node_reject` points | The server dropped its messages for that reason | The reason in `docs/data-schema.md` (Server checks) |
| `trying again in 5 s` in the server log | InfluxDB is down, so nothing is stored or confirmed | `infra/README.md` (InfluxDB) |
| The server stopped with `could not handle a reading` | A bug in the server's checks. That reading and every one after it wait at the broker, so nothing is lost | The error it printed; fix it, then start the server again |

## Live drone state

With `DRONE_PUBLIC_KEY_PATH` set, the server also subscribes to `heimdall/v1/drone/+/state` at QoS 0, the state the drone laptop republishes from the Tello about 10 times a second, signed with the laptop's key. Each state goes through the reading checks with the drone's two changes (`docs/data-schema.md`, Drone state), in order: `unknown_id`, `malformed`, `bad_signature`, `bad_body`, `replay` (a `ts` not newer than the last accepted one), `bad_time` (more than 5 s from the server clock either way). A drop is logged as `dropped a drone state from tello-01: <reason>` with how many that drone has had for that reason, the first time and then at most once every 10 s for the same reason, so a laptop whose every state is dropped gives one line every 10 s, not 10 a second. A `bad_time` line says how many seconds the laptop's clock is off. An accepted state is stored as `drone_state`, and from takeoff to landing gets a `drone_altitude` point, worked out exactly as for a replayed flight (below), by the same code. The log shows `checking live drone state from tello-01` at the start, then `tello-01 took off` and `tello-01 landed`.

Each altitude also goes to the drone laptop, signed with the server's key, on `heimdall/v1/drone/tello-01/altitude`, before it is stored, so the laptop gets it even while InfluxDB is down. Every node's state goes there too, every 5 s, on `heimdall/v1/node/<node>/state`, with or without `DRONE_PUBLIC_KEY_PATH`. Both are sent at QoS 0, not retained; a lost one is replaced by the next (`docs/data-schema.md`, Server to drone laptop). A replayed flight's altitudes are never sent: their old `ts` would mean nothing to the laptop.

The states are checked and stored on a thread of their own, so a slow InfluxDB never holds up the node's readings. A state InfluxDB cannot take is logged and not tried again: the next one comes 100 ms later. At most 50 states (5 s) wait; past that, each new one is dropped and counted as `queue_full`. Without `DRONE_PUBLIC_KEY_PATH`, or with `--replay-flight`, the server unsubscribes from the live state each time it logs in, since the broker keeps the subscription a run with the key made (`docs/issue-log.md`), and a drone state that still arrives is never handled as a reading. With `--replay-flight` the replay is the drone.

## Replay a recorded flight

Before step 7 brought Gjallarhorn's live drone state, the drone altitude and the ceiling alert run on flights Johnny recorded with Gjallarhorn (decision 0010). The logs are in the team's "Heimdall flight logs" Drive folder and stay out of git (decision 0009). With the broker, InfluxDB, and the node running, from this folder:

```
.venv/bin/python -m heimdall_server --replay-flight ~/flight-logs/flight-20261106-131410.jsonl --replay-from 15 --replay-to 95
```

The server runs as usual and also replays the log's Tello states at real speed as `tello-01`, stamped now and spaced as recorded. `--replay-from` and `--replay-to` pick one flight out of a session, in seconds into the log. Each state is stored as a `drone_state` point. From takeoff to landing, each also gets a `drone_altitude` point (`docs/data-schema.md`, Drone altitude):

- Takeoff is the motor timer (`motor_s`) counting again after 2.5 s or more frozen; landing is it frozen for 2.5 s. A first state with the drone on the floor (`tof_cm` 10) counts as frozen for 2.5 s already. The server keeps the drone's barometer as `b0` and the node's pressure as `p0` at takeoff, or, if the node is not `ok` then, its pressure the first time it is `ok` in that flight.
- `alt_m = (baro_m - b0) - (H(p) - H(p0))`, with `p` the node's newest pressure, while the node is `ok`. Otherwise, or before the flight has a `p0`, `alt_m` is the drone's own `h_cm / 100` and `corrected` is false.
- `ceiling_margin_m = CEILING_M - alt_m`, and `ceiling_alert` is true while it is below `CEILING_ALERT_MARGIN_M`.

The log shows `tello-01 took off`, `tello-01 landed`, and at the end how many altitudes were stored, corrected, and over the alert line. When the replay ends, the server keeps running. If InfluxDB cannot take a point, the replay stops the server with that error, since the drone state is live and cannot wait. A broken log line stops it before it starts, naming the line.

The good replay flights, and what the server's code gives for them with the node's pressure held steady (the real node does not publish yet), against the Tello's own distance sensor `tof_cm` while more than 30 cm over the flat floor:

| Flight | Log and window | Altitudes | Peak | `alt_m - tof` over the floor |
|---|---|---|---|---|
| 6 | `flight-20261106-131410.jsonl`, 15 to 95 s | 722 | 2.44 m | mean +0.07 m, spread 0.44 m |
| 14 | `flight-20261106-150747.jsonl`, 25 to 160 s | 1160 | 1.84 m | mean -0.56 m, spread 0.20 m |

What these show:

- Once the motors spin, the barometer reads about 0.5 m high. `b0` is taken at the first motor tick, with the motors already on, which cancels most of that in flight 6.
- In flight 14 the link dropped during takeoff, so the first state after it, which becomes `b0`, has the drone already 70 cm up. Every height in that flight reads about 0.6 m low.
- At touchdown, with `tof_cm` already 10, the barometer dips by 2 to 3 m for under a second, and the frozen motor timer calls the landing only 2 s later. Flight 6 stores 5 altitudes below -0.5 m there, down to -3.1 m; flight 14 stores 40, down to -3.9 m (its 0.6 m offset adds to the dip).
- Flight 8 is the bad-data case: its motor timer freezes in flight while `h` keeps swinging, so the server calls it landed 2.5 s later and stores no altitude after that.

## Make the server's key

The server signs every ack with its own P-256 key, so nobody else with a broker login can light a node's green LED. Make it once, on the machine the server runs on, from this folder:

```
.venv/bin/python -m heimdall_server make-server-key
```

It writes the private key to `SERVER_PRIVATE_KEY_PATH`, readable by this user only, and the public key to `keys/server.pub` at the repo root. Commit `keys/server.pub`: the node's firmware is built with it. Never commit or copy the private key anywhere but a backup only you can open (git ignores `*.pem`, and the hooks refuse a private key). The command never replaces a key that is there: a new key would need new firmware on every node, so it refuses and changes nothing. If the private key is ever lost or leaks, delete both files, run the command again, commit the new `keys/server.pub`, and rebuild the node firmware with it.

On any other machine, such as a fresh clone, `keys/server.pub` is already there, so the command refuses, and the server refuses to start without the private key. To run the real server there, copy the private key from the server's machine to `SERVER_PRIVATE_KEY_PATH` (never through git). To try the server, use the stand-in node instead, which makes a throwaway key (Try it without the node).

## Reset a node after a flash erase

Erasing the node's flash starts its boot counter over at 1, and the server would drop every reading after that as a replay of an older one. So before the node comes back, record the reset (`docs/data-schema.md`, Server checks): from then on the server counts only readings taken after it, and drops any reading taken before it, so nothing from before the erase can be replayed. The history stays in InfluxDB.

1. Unplug the node, so it sends nothing more, and stop the server with Ctrl-C. The server reads each node's latest reset on the node's first message after it starts, so a running server would not see a new one.
2. Wait one minute, then from this folder, with the node's id and why:

   ```
   .venv/bin/python -m heimdall_server reset-node node-01 --reason "flash erased"
   ```

   It prints `reset node-01 at 2026-11-12T01:30:00.000+00:00 (flash erased)` once InfluxDB has it. If InfluxDB cannot be reached or an InfluxDB key is missing, it prints an error and exits 1: the reset was not recorded, so fix that and run it again. A node id outside `a-z`, `0-9`, and `-`, or a reason that is empty or more than one line, exits 2 and records nothing.

   Why the node stays off and you wait: the server counts any reading stamped after the reset as new, and it accepts readings stamped up to 60 s ahead of its own clock. A reading from before the erase stamped after the reset would count as the newest, and every reading after the erase, with its boot counter back at 1, would then drop as a replay until the next reset.
3. Erase and flash the node now if you have not yet. Start the server again, then plug the node in.

## Clear a held tamper

Once a node's reading says `tamper: true`, the server keeps the node `tamper` until an operator clears it (`docs/data-schema.md`, Node state; `docs/adr/0006-server-holds-tamper-until-cleared.md`). Re-arming or disarming the node with its button is not enough, so whoever moved the node cannot hide it. While held, its acks say `tamper`, so its green REF OK LED stays off, and the drone altitude is not corrected with its pressure.

1. Check the node: that it is where it should be and its mount is sound. Re-arm it with a short press, so its readings say `tamper: false` again. A reading that says `tamper: true` after the clear starts a new hold.
2. From this folder, with the node's id and why:

   ```
   .venv/bin/python -m heimdall_server clear-tamper node-01 --reason "mount checked, re-armed"
   ```

   It prints `cleared tamper on node-01 at 2026-11-23T18:00:00.000+00:00 by andrew (mount checked, re-armed); a running server takes it up within 5 s, and a stopped one when it starts` once InfluxDB has it, and stores your login on this machine with the reason, so the record says who cleared it. It needs `NODE_PUBLIC_KEY_PATH` as well as the InfluxDB keys, and refuses a node the server has no key for, such as the typo `node-1`, with exit 1. It fails as `reset-node` does otherwise: exit 1 with an error when InfluxDB cannot take it, exit 2 for a bad node id or reason, and nothing is recorded either way. It does not reset the node's replay checks; that is `reset-node`, for a flash erase, which in turn does not clear a hold.
3. No restart is needed: a running server reads the newest clear at every 5 s state tick and logs `server: INFO node-01 tamper cleared at ...`, then the node's new state. A reading that says `tamper: true` taken at or after the clear holds the node again (`docs/adr/0006-server-holds-tamper-until-cleared.md` has the clock limit).

## Gap report after the reliability run

The 72 h run is graded on uptime, readings expected against received, and every gap with its cause. After the run, with InfluxDB up (it needs only the InfluxDB keys), from this folder, with the run's start and end as ISO 8601 UTC times:

```
.venv/bin/python -m heimdall_server gap-report --start 2026-11-20T18:00:00Z --end 2026-11-23T18:00:00Z --csv gaps.csv
```

`--node` picks the node (default `node-01`); `--start` and `--end` are required, and `--end` is not part of the range. It reads the node's `node_reading`, `node_state`, `node_reject`, and `node_reset` points and prints:

- the readings expected (one per 5 s of the range) against received, as counts and a percentage;
- the uptime, the share of the range not inside a gap longer than 15 s;
- every gap longer than 15 s between neighbouring readings, including the one from `--start` to the first reading and from the last reading to `--end`, and also every `seq` jump or boot change between neighbouring readings however short the time between them (a single missed reading, a quick reboot), each with its start, end, length, and labels. The short ones do not count against the uptime; a line says how many there are;
- the `node_reject` totals by reason over the range.

`--csv PATH` also writes one row per gap: start, end, seconds, labels, details. A gap can have several labels:

| Label | Meaning |
|---|---|
| `reboot` | The boot number after the gap is higher than before it (shown as before -> after). Listed even when under 15 s |
| `server-down` | No `node_state` point for more than 15 s inside the gap. The server writes one every 5 s while it runs, so the server itself was not running |
| `node-offline` | The server was up for more than 15 s of the gap (its `node_state` points kept arriving) but no readings came: the node or its link was down |
| `rejects` | `node_reject` points inside the gap, with a count per reason |
| `reset` | A `node_reset` point inside the gap, with its reason |
| `seq-jump` | The same boot on both sides, but `seq` jumped by more than 1; shows how many readings were missed by `seq`. Listed even when under 15 s |
| `unknown` | None of the above was found. It is also given when the range has no `node_state` point at all, since then the server's state cannot be judged |

A gap is not listed twice: a long gap that holds a seq jump or reboot is one entry with that label. A gap with no readings on one side, such as at the start or end of the range, gets no `reboot` or `seq-jump`. Readings are ordered by their time. If InfluxDB cannot be reached, the command prints the error and exits 1; a missing option or a bad time exits 2.

## Test and lint

```
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

`tests/test_server_with_broker.py` and `tests/test_subscriber_acks.py` start their own broker from `infra/` (project `heimdall-server-test`, host port 18886, plus `heimdall-server-test-own` on 18887 for tests that stop the broker or change its certificate) with throwaway certificates and passwords, and remove it afterwards; they need Docker running and are skipped, with the reason shown, when Docker is not. `tests/test_store.py`, `tests/test_store_events.py`, `tests/test_reset_node.py`, `tests/test_clear_tamper.py`, `tests/test_gaps_influxdb.py`, `tests/test_restart_state.py`, and the restart test in `tests/test_pipeline.py` start their own InfluxDB from `infra/` (project `heimdall-server-test-influxdb`, host port 18088) with throwaway passwords, make the server's token with `infra/influxdb/server-token.sh` as `infra/README.md` does, and remove it afterwards; they also need Docker and are skipped when it is not running. `tests/fake_node.py` stands in for the node: it signs readings as `docs/data-schema.md` defines them, with a throwaway key made for each test; `tests/stand_in_node.py` uses it to send readings by hand (Try it without the node).
