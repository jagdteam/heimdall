# infra

Docker Compose for the services heimdall runs on a laptop. `docker-compose.yml` and a `.dockerignore` are added in step 3. Every password and token comes from `.env` at the repo root and is never written in the compose file.

Filled in by step:

- Step 3: Mosquitto, the MQTT broker, with TLS on port 8883.
- Step 5: InfluxDB and Grafana.
- Step 7: FreeTAKServer (TCP 8087) for the ungraded drone demo.

These services run on a team machine, not on hosted services (ADR 0005). That machine stays on through the 72 h run, on a network the node can join.

## The broker

Mosquitto 2.1 in Docker, listening only on TLS port 8883. Every client logs in, and each login may use only its own topics (`mosquitto/acl`):

| Login | Publishes | Reads |
|---|---|---|
| `node-01` | `heimdall/v1/node/node-01/reading` | `heimdall/v1/node/node-01/ack` |
| `server` | `heimdall/v1/node/+/ack` | `heimdall/v1/node/+/reading`, `heimdall/v1/drone/+/state` |
| `tello-01` (step 7) | `heimdall/v1/drone/tello-01/state` | `heimdall/v1/node/+/reading` |

The server always logs in as `server`. The broker holds up to 60,000 readings (over 83 h) for an offline server and keeps them across restarts.

### Start it

You need Docker running. From the repo root:

1. Make the TLS files once per machine, naming each address the node or the server will use to reach this machine (on a Mac, `ipconfig getifaddr en0` prints its Wi-Fi IP):

   ```
   bash infra/make-certs.sh 192.168.1.50
   ```

   This writes `infra/certs/` (gitignored). `ca.crt` is public: the node and the server need a copy to trust the broker. The `.key` files never leave this machine.

2. In `.env`, set `MQTT_PASSWORD` (the server's login) and `MQTT_NODE_01_PASSWORD` (the node's login) to new random values, one each from `openssl rand -hex 24`. Keep to letters and digits, as `openssl rand -hex` gives: Docker Compose reads a `$` as the start of a variable. The broker refuses to start while either is empty or `change-me`, or holds a `$`.

3. Start the broker and check it is running:

   ```
   cd infra
   docker compose --env-file ../.env up -d
   docker compose --env-file ../.env logs mosquitto
   ```

   The log ends with `mosquitto version 2.1.2 running`.

To stop it, run `docker compose --env-file ../.env down` from `infra/`; queued messages are kept. `down -v` also deletes them.

When this machine's address changes, run `make-certs.sh` again with the new address, then `docker compose --env-file ../.env restart mosquitto`. It keeps the CA, so the node needs no new firmware.

### Test it

```
bash infra/tests/test-make-certs.sh
bash infra/tests/test-broker.sh
```

The broker tests start their own broker (project `heimdall-test`, host port 18883) with throwaway certificates and passwords, and remove it when done. Variables exported in your shell, such as a loaded `.env`, never reach it. They take about 45 s and need Docker running.
