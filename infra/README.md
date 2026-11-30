# infra

Docker Compose for the services heimdall runs on a laptop. Every password and token comes from `.env` at the repo root and is never written in the compose file.

Filled in by step:

- Step 3: Mosquitto, the MQTT broker, with TLS on port 8883.
- Step 5: InfluxDB and Grafana, on this machine's loopback only.
- Step 7: FreeTAKServer, over TLS only (HMDL-17), for the ungraded drone demo.

These services run on a team machine, not on hosted services (ADR 0005). That machine stays on through the 72 h run, on a network the node can join.

## The broker

Mosquitto 2.1 in Docker, listening only on TLS port 8883. Every client logs in, and each login may use only its own topics (`mosquitto/acl`):

| Login | Publishes | Reads |
|---|---|---|
| `node-01` | `heimdall/v1/node/node-01/reading` | `heimdall/v1/node/node-01/ack` |
| `server` | `heimdall/v1/node/+/ack`, `heimdall/v1/node/+/state`, `heimdall/v1/drone/+/altitude` | `heimdall/v1/node/+/reading`, `heimdall/v1/drone/+/state` |
| `tello-01` (step 7) | `heimdall/v1/drone/tello-01/state` | `heimdall/v1/node/+/reading`, `heimdall/v1/node/+/state`, `heimdall/v1/drone/tello-01/altitude` |
| `floor-view` (floor display) | nothing | `heimdall/v1/node/+/state`, `heimdall/v1/drone/tello-01/altitude` |

`tello-01` and `floor-view` exist only while their passwords, `MQTT_TELLO_01_PASSWORD` and `MQTT_FLOOR_VIEW_PASSWORD`, are set in `.env`; a set one gets the same checks as the others. The floor display has a login of its own because a login has one connection at a time (below), and the drone laptop already uses `tello-01`. Only the server publishes node state and drone altitude, signed with its key, for the drone laptop and the floor display (`docs/data-schema.md`, Server to drone laptop).

The server always logs in as `server`. The broker holds up to 60,000 readings (over 83 h) for an offline server and keeps them across restarts. It refuses any message over 4 KiB (`max_packet_size` in `mosquitto/mosquitto.conf`), so no login can fill that queue with huge messages. It also refuses retained messages (`retain_available false`), which nothing in Heimdall uses, so no reading or ack is kept on the broker and handed to a later subscriber as if it were new.

One login means one session: the broker names each client's session after its login, whatever client id the client sends (`use_username_as_clientid`). So no login can take over another's session, such as the server's with its queued readings. It also means each login has one connection at a time: a second connection as the same login pushes the first off, and one that starts clean throws away that login's queued messages. Never log in as `server` by hand while the server's readings matter.

Updating a broker that ran before this rule (HMDL-62): the server's old session, `heimdall-server`, can no longer be reached and keeps collecting readings. Once the server has stored everything (its log goes quiet), run `docker compose --env-file ../.env down` from `infra/`, then `docker volume rm heimdall_mosquitto-data`, then start it again. This deletes only the broker's queued messages; readings in InfluxDB and Grafana's settings stay.

## InfluxDB and Grafana

InfluxDB 2 keeps every reading in the bucket `heimdall` for 30 days, in the layout `docs/data-schema.md` gives. Grafana shows them. Its InfluxDB data source and its dashboards load from `dashboard/` at every start, so a fresh start needs no clicking.

| Service | Reached at | Logins |
|---|---|---|
| InfluxDB | `http://localhost:8086` | `admin` (`INFLUXDB_ADMIN_PASSWORD`); the server's token, which can read and write the bucket only (`INFLUXDB_TOKEN`); `grafana`, read only (`GRAFANA_INFLUXDB_PASSWORD`) |
| Grafana | `http://localhost:3000` | `admin` (`GRAFANA_ADMIN_PASSWORD`); no visitors without a login, and no sign-up |

Both listen on this machine's loopback, 127.0.0.1, only, so nothing off the machine can reach them and their plain HTTP never leaves it. The server runs on this machine too, outside Docker, and reaches InfluxDB there; Grafana reaches it inside Docker.

The three passwords, the org, and the bucket are read only on the first start, while the volumes are empty. Changing one in `.env` later changes nothing until you start over with `down -v`, which deletes every reading, queued message, and Grafana setting.

## Start it

You need Docker running. From the repo root:

1. Make the TLS files once per machine, naming each address the node or the server will use to reach this machine (on a Mac, `ipconfig getifaddr en0` prints its Wi-Fi IP):

   ```
   bash infra/make-certs.sh 192.168.1.50
   ```

   This writes `infra/certs/` (gitignored). `ca.crt` is public: the node and the server need a copy to trust the broker. The `.key` files never leave this machine.

2. In `.env`, set each of these to a new random value, one each from `openssl rand -hex 24`: `MQTT_PASSWORD` (the server's broker login), `MQTT_NODE_01_PASSWORD` (the node's broker login), `INFLUXDB_ADMIN_PASSWORD`, `GRAFANA_ADMIN_PASSWORD`, and `GRAFANA_INFLUXDB_PASSWORD`. Keep to letters and digits, as `openssl rand -hex` gives: Docker Compose reads a `$` as the start of a variable. Each service refuses to start while its passwords are empty, `change-me`, or shorter than 8 characters, and the broker also refuses a `$`. To run the floor display, set `MQTT_FLOOR_VIEW_PASSWORD` the same way and give the display the same value.

3. Start everything and wait until it is ready:

   ```
   cd infra
   docker compose --env-file ../.env up -d --wait
   docker compose --env-file ../.env logs mosquitto
   ```

   The first start takes about 20 s while InfluxDB sets itself up. The broker's log shows `mosquitto version 2.1.2 running`, followed by a line every 10 s as it saves its queue.

4. Make the server's InfluxDB token, which can read and write the bucket and do nothing else: the server writes every reading, and at start reads back the last one it accepted, so a restart does not reopen replays. This prints the token; put it in `.env` as `INFLUXDB_TOKEN`:

   ```
   docker compose --env-file ../.env exec influxdb sh /server-token.sh
   ```

5. Open `http://localhost:3000/d/heimdall` on this machine, the Heimdall dashboard (`dashboard/README.md`), and log in as `admin` with `GRAFANA_ADMIN_PASSWORD`.

To stop it, run `docker compose --env-file ../.env down` from `infra/`; queued messages, readings, and Grafana's settings are kept. `down -v` also deletes them.

Every clone names this stack `heimdall`, so on one machine all clones share one stack and its data: `down -v` in any of them deletes the readings of all. To rehearse from a second clone on the stack's machine, stop the stack first (both use the same ports), then run `export COMPOSE_PROJECT_NAME=heimdall-rehearsal` in that clone's terminal before its `docker compose` commands. It then gets a stack and data of its own.

When this machine's address changes, run `make-certs.sh` again with the new address, then `docker compose --env-file ../.env restart mosquitto`. It keeps the CA, so the node needs no new firmware.

## The 72 h run machine

The run needs the stack and the server up for 72 h straight, with every gap explained (HMDL-39, HMDL-40). On the run's machine, after Start it above:

1. On Windows, keep it awake and reachable: in PowerShell opened with "Run as administrator", from the repo root, run `powershell -ExecutionPolicy Bypass -File infra\prep-windows-run-machine.ps1`. It turns off sleep and hibernate on mains power, makes closing the lid do nothing, and lets the node reach the broker (TCP 8883) and find the PC by name (UDP 5353) on any network profile. `-Undo` puts it back after the run. On a Mac, `caffeinate -s` in a terminal left open does the same for sleep.
2. Pause Windows Update for the run (Settings, Windows Update, Pause updates), so it never restarts the PC on its own.
3. In Docker Desktop, turn on "Start Docker Desktop when you sign in". Each service has `restart: unless-stopped`, so once Docker is up after a reboot the stack comes back by itself. Docker Desktop starts only after someone signs in, so a reboot still needs a sign-in: log the time as a gap.
4. Start the server with `nohup bash server/run-forever.sh &` from the repo root (Git Bash on Windows). It starts the server again 5 s after any exit and writes everything to `server/logs/` (gitignored), with a `run-forever:` line for each start and exit, so each restart has a time and a reason.

## Test it

```
bash infra/tests/test-make-certs.sh
bash infra/tests/test-broker.sh
bash infra/tests/test-stack.sh
bash infra/tests/test-dashboard.sh
```

The broker tests start their own broker (project `heimdall-test`, host port 18883). The stack tests and the dashboard tests each start their own broker, InfluxDB, and Grafana: project `heimdall-stack-test` on host ports 18884, 18086, and 13000, and project `heimdall-dashboard-test` on 18885, 18087, and 13001. Each uses throwaway certificates and passwords and removes them when done, so any of them can run at once. Variables exported in your shell, such as a loaded `.env`, never reach them. The dashboard tests wait out the ceiling alert's checks, so they take about 2 minutes, against under a minute for the others. All need Docker running.
