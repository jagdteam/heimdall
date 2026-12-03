# ADR 0012: A reading is confirmed to the broker only after it is stored

- Status: Accepted
- Date: 2026-11-12
- Decided by: giuseppi

## Context

A reading must never be dropped silently while InfluxDB is down. The server subscribes at QoS 1 with a session that never expires, on a Mosquitto with `persistence true` and `max_queued_messages 60000` (about 83 h of one node's readings). By default paho-mqtt confirms (PUBACKs) a message as soon as `on_message` returns. `docs/data-schema.md` (Server checks) orders the work: store, record `(boot, seq)`, then ack the node; a QoS 1 resend is a `duplicate`.

## Decision

- The server confirms each reading to the broker only after its `node_reading` or `node_reject` point is stored, with paho-mqtt's `manual_ack`.
- `on_message` only queues. One worker thread handles messages in arrival order: check, store, ack the node, then confirm to the broker.
- A failed store is logged and tried again every 5 s. That message stays unconfirmed and later ones wait behind it, so order and the `(boot, seq)` rule hold.
- The broker sends the server at most 20 unconfirmed messages at once (MQTT 5 Receive Maximum), so the rest wait at the broker, not in memory.

## Rejected options

- Hold failed readings in the server's memory: all are lost if the server stops.
- Block in `on_message` until the store works: paho's keepalives stop and the broker drops the connection.
- Spool to a local file: a second store to keep in step with InfluxDB, for what the broker already does.

## Consequences

- Nothing unstored is ever confirmed, even across a crash: the broker resends it after a reconnect, and a resend of a stored one counts as `duplicate`.
- While InfluxDB is down the node goes stale after 15 s and the drone falls back to its own height (ADR 0007).
- Tests: `server/tests/test_pipeline.py` and `server/tests/test_subscriber_acks.py`.
