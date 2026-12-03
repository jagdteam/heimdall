# Runbook

How to run Heimdall and what to do when something shows. Operational steps only: why things work as they do is in `docs/data-schema.md` and `docs/adr/`.

Everything but the node runs on one team machine. Commands start from the repo root unless a step says `infra/` or `server/`. Never print or paste `.env`, and never put a password in a message or a log. Where this runbook gives a key name, the value is in `.env` (or `node/include/secrets.h` for the node).

Where to look first:

| What | Where |
|---|---|
| Dashboard | `http://localhost:3000/d/heimdall` on the team machine; log in as `admin` with `GRAFANA_ADMIN_PASSWORD` |
| Server log | The terminal it runs in (lines start with `server:`), or `server/logs/` under `run-forever.sh` |
| Broker log | `docker compose --env-file ../.env logs mosquitto`, from `infra/` |
| Node | Serial monitor (`pio device monitor` from `node/`), the OLED, and the LEDs |

## Start the stack

Once per machine, then per start. Needs Docker running, git, bash, and Python 3.11 or newer.

1. Turn on the git hooks and make the config files, once per clone (`README.md`, Setup):

   ```
   git config core.hooksPath .githooks
   cp .env.example .env
   cp node/include/secrets.example.h node/include/secrets.h
   ```

2. Make the TLS files, once per machine, naming each address the node or the server uses to reach this machine. The node needs the machine's `.local` name (`node/README.md`, Publishing to the broker):

   ```
   bash infra/make-certs.sh <address-or-name>
   ```

3. In `.env`, set `MQTT_PASSWORD`, `MQTT_NODE_01_PASSWORD`, `INFLUXDB_ADMIN_PASSWORD`, `GRAFANA_ADMIN_PASSWORD` and `GRAFANA_INFLUXDB_PASSWORD`, each to its own value from `openssl rand -hex 24`. Letters and digits only. Also set `MQTT_HOST`, `CEILING_M` (the room's ceiling in metres above the takeoff point) and leave the other keys as `.env.example` has them.

4. Start the broker, InfluxDB and Grafana, and wait until they are ready:

   ```
   cd infra
   docker compose --env-file ../.env up -d --wait
   docker compose --env-file ../.env logs mosquitto
   ```

   The first start takes about 20 s. The broker log shows `mosquitto version 2.1.2 running`.

5. Make the server's InfluxDB token and put what it prints in `.env` as `INFLUXDB_TOKEN`:

   ```
   docker compose --env-file ../.env exec influxdb sh /server-token.sh
   ```

6. Set up the server, from `server/`:

   ```
   python3 -m venv .venv
   .venv/bin/pip install -c constraints.txt -e ".[dev]"
   ```

   The server needs its own private key, which signs every ack. On the one machine that runs the server, make it once with `.venv/bin/python -m heimdall_server make-server-key`. It refuses if `keys/server.pub` already exists: then copy the private key from the server's machine to the path in `SERVER_PRIVATE_KEY_PATH`, never through git.

7. Run the server, from `server/`:

   ```
   .venv/bin/python -m heimdall_server
   ```

   Wait for `subscribed to heimdall/v1/node/+/reading`. Stop it with Ctrl-C. Run one server per broker.

8. For an unattended run, from the repo root, use the restart loop instead of step 7. It starts the server again 5 s after any exit and writes `server/logs/`:

   ```
   nohup bash server/run-forever.sh &
   ```

   On Windows, also: in an administrator PowerShell, `powershell -ExecutionPolicy Bypass -File infra\prep-windows-run-machine.ps1` (sleep off, lid does nothing, ports open; `-Undo` puts it back); pause Windows Update; turn on "Start Docker Desktop when you sign in". On a Mac, leave `caffeinate -s` running. After a reboot Docker brings the stack back by itself once someone signs in; start `run-forever.sh` again.

Check it works: the node's state tile on the dashboard reads REF OK once the node is up, armed and sending.

To stop the stack: `docker compose --env-file ../.env down` from `infra/`. It keeps queued readings, data and Grafana's settings. Never run `down -v` unless you mean to delete all of them. All clones on one machine share one stack, so `down -v` in any clone deletes everyone's readings.

If the machine's address changes: run `make-certs.sh` again with the new address, then `docker compose --env-file ../.env restart mosquitto`, from `infra/`. The node needs no new firmware.

## Flash and arm the node

You need PlatformIO. On Windows, install the Silicon Labs CP210x driver first.

1. Fill `node/include/secrets.h` with the real values: `WIFI_SSID`, `WIFI_PASSWORD`, `MQTT_HOST` (the broker's `.local` name, in lower case on Windows, with `_` written as `-`), `MQTT_PORT` (8883), `MQTT_USERNAME` (`node-01`) and `MQTT_PASSWORD` (the value of `MQTT_NODE_01_PASSWORD` in `.env`). The Wi-Fi must be 2.4 GHz, WPA2-Personal. If the node and the broker end up on different subnets (as on ResNet Mobile), `.local` names do not resolve: use the broker machine's DNS name, and make the broker certificate with that name.
2. Make sure `infra/certs/ca.crt` exists (step 2 above) and `keys/server.pub` is in the repo: the build puts both into the firmware.
3. From `node/`:

   ```
   pio run -e esp32 -t upload
   pio device monitor
   ```

   Add `--upload-port COMn` to the first command if more than one port is found. Ctrl+C quits the monitor.
4. Watch the serial lines: `WIFI: connected <ip>`, `TIME: set`, `MQTT: connected`, then `SENT`, `PUBACK` and `ACK: ... state=<state>` for each reading.
5. Arm it: a short press of the button (D32). It prints `ARMING`, then `ARMED` about 1.5 s later. Once the server has accepted a reading and sent an `ok` ack, the green LED and REF OK come on, within about 15 s.

To disarm, hold the button for 3 s. To re-arm after a tamper, press it briefly.

Never leave `env:esp32_hangtest` on a node that is kept. Never flash `node/provision/` to a node: it is the one-time program that locks the chip, and our chip is already locked. If the node's flash is erased, do the next section before it comes back. After updating from an older build, re-arm once: the node boots disarmed.

The server commands in the next two sections use `.venv/bin/python`; on Windows use `.venv\Scripts\python`.

## Reset a node after a flash erase

Erasing the flash starts the boot counter at 1, and the server would drop every reading as a `replay`. Record the reset first (`server/README.md`):

1. Unplug the node. Stop the server with Ctrl-C (or stop `run-forever.sh`), so it reads the new reset when it starts.
2. Wait one minute. Then, from `server/`:

   ```
   .venv/bin/python -m heimdall_server reset-node node-01 --reason "flash erased"
   ```

   It prints `reset node-01 at <time> (flash erased)`. If it exits 1, InfluxDB could not be reached or a key is missing: fix that and run it again. Exit 2 means a bad node id or reason; nothing was recorded.
3. Erase and flash the node if you have not yet. Start the server again, then plug the node in.

After a stand-in node run, record a reset the same way with `--reason "stand-in run"` before the real node sends.

## Clear a held tamper

The server keeps a node in `tamper` until an operator clears it, even after a re-arm (`docs/adr/0006-server-holds-tamper-until-cleared.md`).

1. Go to the node. Check it is where it should be and its mount is sound. Press the button briefly to re-arm, so its readings say `tamper: false`.
2. From `server/`, with your reason:

   ```
   .venv/bin/python -m heimdall_server clear-tamper node-01 --reason "mount checked, re-armed"
   ```

   It prints `cleared tamper on node-01 at <time> by <you> (<reason>)`. It refuses a node id the server has no key for (exit 1), and exits 2 on a bad id or reason. Nothing is recorded in those cases.
3. No restart is needed. Within 5 s the server logs `server: INFO node-01 tamper cleared at ...` and then the node's new state. A new reading with `tamper: true` holds the node again.

## Back up InfluxDB

Do this before any restart of InfluxDB, any `down -v`, and at the end of a long run. InfluxDB keeps readings for 30 days. From `infra/`, as the admin login the container already has:

```
docker compose --env-file ../.env exec influxdb influx backup /tmp/heimdall-backup
docker compose --env-file ../.env cp influxdb:/tmp/heimdall-backup ~/heimdall-backups/backup-<date>
```

The 72 h run's backup was made this way with `influx backup`, as admin, on Gusion. The two lines above were written for this runbook from the `influx` and Docker Compose commands and have not been run as written: try them once on a quiet stack. Restoring is not covered here.

## When something shows

The node state comes from the server (`docs/data-schema.md`, Node state) and shows on the dashboard and on the node's REF line. The first state that matches wins: `rejecting`, `tamper`, `stale`, `unarmed`, `ok`.

| You see | Go to |
|---|---|
| Alert "Drone near the ceiling" | Ceiling alert |
| Node state Stale, or REF line `STALE` or `NO ACK` | Stale |
| Node state Tamper, orange LED, buzzer | Tamper |
| Node state Unarmed | Unarmed |
| Node state Rejecting, or REF line `REJECTING` | Rejecting |
| `lost the broker` or `reconnecting to the broker failed` in the server log | Broker down |
| Server stopped, or `run-forever:` lines in its log | Server down |
| `trying again in 5 s` in the server log | InfluxDB down |

### Ceiling alert

The alert fires when the server has flagged the drone inside the ceiling margin (`CEILING_ALERT_MARGIN_M`, 0.5 m) in the last 15 s, checked every 10 s. It shows on the altitude panel and in Grafana's alert list. It sends no email or message, so someone must be watching.

1. Tell the pilot: the drone is near the ceiling. Lower it or land it.
2. Check the height is real. On the altitude panel, a thick orange line marked "Not corrected" means the node was not `ok`, so the server used the drone's own height. Fix the node's state first (below).
3. If it fires on a drone well below the ceiling, check `CEILING_M` in `.env` is the room's ceiling above the takeoff point. After changing it, restart the server.
4. The alert ends by itself once the server stops flagging the drone. "No drone data" is not an alert.

### Stale

The node's newest accepted reading is more than 15 s old. Find which case it is (`server/README.md`, Why is a node stale):

| What you see | Do |
|---|---|
| `seq ... missed` in the server log | The node skipped readings. Read its serial log: each skip is an `ERROR:` line naming the field |
| `node-01 started boot N` in the server log | The node rebooted. Read its serial log from the start |
| Readings arrive late, with no gap in `seq` | The node lost Wi-Fi or the broker and is sending what it kept. Wait; check the broker log |
| Nothing, and the broker log shows `node-01` disconnected | Check the node's power, Wi-Fi (2.4 GHz, WPA2-Personal) and serial log |
| `dropped a message from node-01: <reason>` | See Rejecting |
| `trying again in 5 s` | See InfluxDB down |

The node retries Wi-Fi after 1 s, then 2, 4, 8, 16, 32 and at most 60 s between tries, and keeps taking and queueing readings meanwhile.

### Tamper

The node reports it was moved or bumped. Its orange LED is on and its buzzer beeps for 30 s. Its acks say `tamper`, so the green LED stays off, and the drone height is not corrected with its pressure. Check the node, then follow Clear a held tamper. If it trips again at once, check the mount and the MPU-6050 wiring; a serial line `TAMPER: MPU-6050 lost` means the sensor stopped answering.

### Unarmed

The node's readings say `armed: false`. Press the button briefly to arm it (`ARMING`, then `ARMED`). A node just flashed or disarmed with a 3 s hold is unarmed until then.

### Rejecting

The server dropped a message on the node's topic in the last 60 s, for a reason other than `duplicate`. The state ends by itself 60 s after the last drop. The server log line names the reason (`server: WARNING dropped a message from node-01: <reason>`), and the dashboard counts them by reason:

| Reason | Do |
|---|---|
| `unknown_id` | The server has no public key for that node id. Check `NODE_PUBLIC_KEY_PATH` and the id |
| `malformed`, `bad_body` | The message is not in the format of `docs/data-schema.md`. Check the node runs the current firmware |
| `bad_signature` | The signature does not match `keys/node-01.pub`. Check that file is the node's key. If nothing was changed, tell the team: someone may be sending forged messages |
| `replay` | An older `(boot, seq)` or a time before the latest reset. After a flash erase, see Reset a node after a flash erase |
| `bad_time` | The time is more than 60 s ahead of the server's clock, or over 7 days old. Check the server machine's clock and that the node printed `TIME: set` |

### Broker down

The node's `MQTT: lost` appears, and readings stop. The server logs each failed reconnect and keeps trying.

1. From `infra/`: `docker compose --env-file ../.env ps`, then `docker compose --env-file ../.env logs mosquitto`.
2. Start it: `docker compose --env-file ../.env up -d --wait`.
3. The node keeps queuing signed readings in flash (about 5.9 h) and sends them oldest first when the broker is back. The server needs no restart unless it stopped with an error.
4. If the server stopped because the broker refused its password or its certificate did not check out, fix `MQTT_PASSWORD` or `MQTT_CA_FILE` (copy `ca.crt` from the broker's machine), then start the server again. If the address changed, see If the machine's address changes.

### Server down

The broker keeps up to 60,000 readings for an offline server, so nothing is lost. The node goes stale after 15 s and its REF OK goes off 10 to 15 s after acks stop.

1. If `run-forever.sh` is running, it starts the server again 5 s after an exit. Check `server/logs/` for the `run-forever:` lines and the exit code.
2. If not, start the server (Start the stack, step 7 or 8). It handles the waiting readings in order.
3. The server stops by itself, on purpose, when the broker refuses its password, when the broker's certificate does not check out, or when another copy logs in. Fix the cause. Never log in as `server` by hand while readings matter.
4. If it stopped with `could not handle a reading`, that is a bug in the server's checks. The reading and every one after it wait at the broker. Keep the printed error, fix it, and start the server again.

### InfluxDB down

The server logs each failure ending `trying again in 5 s` and tries the same reading again. Nothing is stored or confirmed meanwhile; the broker holds the readings. Check and start InfluxDB from `infra/`: `docker compose --env-file ../.env ps`, then `docker compose --env-file ../.env up -d --wait`. The server needs no restart.

## After an outage: list the gaps

With InfluxDB up, from `server/`, with the start and end as UTC times:

```
.venv/bin/python -m heimdall_server gap-report --start 2026-11-20T21:55:02Z --end 2026-11-23T21:55:02Z --csv gaps.csv
```

It prints readings expected against received, the uptime, every gap with a label (`reboot`, `server-down`, `node-offline`, `rejects`, `reset`, `seq-jump`, `unknown`) and the reject totals. `--node` picks another node. Put `--env-file PATH` before the command to use another env file.
