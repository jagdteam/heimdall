# infra

Docker Compose for the services heimdall runs on a laptop. `docker-compose.yml` and a `.dockerignore` are added in step 3. Every password and token comes from `.env` at the repo root and is never written in the compose file.

Filled in by step:

- Step 3: Mosquitto, the MQTT broker, with TLS on port 8883.
- Step 5: InfluxDB and Grafana.
- Step 7: FreeTAKServer (TCP 8087) for the ungraded drone demo.

These services run on a team machine, not on hosted services (ADR 0005). That machine stays on through the 72 h run, on a network the node can join.

Start-up instructions: added in step 3.
