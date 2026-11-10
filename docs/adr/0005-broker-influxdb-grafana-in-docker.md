# ADR 0005: Run the broker, InfluxDB, and Grafana in Docker

- Status: Accepted
- Date: 2026-11-09
- Decided by: the team

## Context

ADR 0002 planned HiveMQ Cloud's free tier as the broker, with Mosquitto in Docker for local development only, and the dashboard could run on Grafana Cloud's free tier or in Docker. The server needs a machine that stays on through the 72 h run either way. The review team reads the repo looking for exposed services and default credentials.

## Decision

Mosquitto, InfluxDB, and Grafana run together in Docker Compose (`infra/`) on a team machine the node can reach. Mosquitto listens only on TLS port 8883, refuses anonymous logins, and limits each login to its own topics: the node publishes its readings and reads its acks; the server reads readings and drone state and publishes acks; the drone laptop publishes its drone state and reads readings. Grafana reads InfluxDB inside Docker, and its dashboards load from `dashboard/`.

## Rejected options

- HiveMQ Cloud's free tier: an outside account, and free tiers may not offer per-login topic rules.
- Grafana Cloud's free tier: it needs InfluxDB reachable from the internet, or a second hosted database, plus one more account and token.

## Consequences

- The team makes its own certificate authority for TLS, and the node trusts it (step 3).
- The broker's machine stays on and awake through the 72 h run, on a network the node can join (step 6).
- Moving to a hosted broker later needs new node firmware, since the node trusts only our certificate authority, plus a new `MQTT_CA_FILE` and the logins and topic rules rebuilt there.
- Anyone with the repo starts the whole stack with the steps in `infra/README.md`.
