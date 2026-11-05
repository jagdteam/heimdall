# infra

Docker Compose for the services heimdall runs on a laptop. `docker-compose.yml` and a `.dockerignore` are added in step 3. Every password and token comes from `.env` at the repo root and is never written in the compose file.

Filled in by step:

- Step 3: Mosquitto, the local MQTT broker for development, with TLS on port 8883.
- Step 5: InfluxDB and Grafana.
- Step 7: FreeTAKServer (TCP 8087) for the ungraded drone demo.

The planned hosted broker is the HiveMQ Cloud free tier; Mosquitto here is for local development.

Start-up instructions: added in step 3.
