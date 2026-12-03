# ADR 0011: InfluxDB listens on the machine's loopback only

- Status: Accepted
- Date: 2026-11-11
- Decided by: giuseppi

## Context

InfluxDB was first reachable only inside the Docker compose network. The Python server runs on the host (`.venv/bin/python -m heimdall_server`), not in Docker, so it could not write to it. Grafana was already published on 127.0.0.1 only.

## Decision

- InfluxDB's port 8086 is published on the machine's loopback, 127.0.0.1, only: the server on the same machine reaches it, and nothing off the machine can.
- Every InfluxDB request still needs a token or a login, and Grafana reads with its own read-only login.
- The stack test checks that Grafana and InfluxDB answer on 127.0.0.1 only (`infra/tests/test-stack.sh`).

## Rejected options

- The compose network only: the server would have had to become a Docker service in the same compose file, more work a week before Lab 5.
- Published on every interface: anyone on the same Wi-Fi could reach InfluxDB, which a reviewer would rightly flag.

## Consequences

- The server's `INFLUXDB_URL` is `http://localhost:8086` (`.env.example`). The traffic never leaves the machine, so plain HTTP there does not break the rule of no plaintext traffic on the network.
- If the server ever moves into the compose file, the loopback port can go.
