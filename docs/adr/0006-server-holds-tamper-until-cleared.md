# ADR 0006: The server holds a tamper until an operator clears it

- Status: Accepted by Andrew, pending team review in the pull request.
- Date: 2026-11-23
- Decided by: Andrew

## Context

A short press on the node's button re-arms it and a 3 s hold disarms it; both set `tamper` back to `false` (`node/README.md`, Arm, disarm, tamper). The server's node state looked only at the newest reading, so after a tamper one press made the node `ok` again, erasing the evidence.

## Decision

From the first accepted reading with `tamper: true`, the server holds the node `tamper` until an operator runs `clear-tamper NODE --reason TEXT`, which writes a `node_tamper_clear` point. A re-arm, a disarm, a restart, or `reset-node` does not end it. At start the server reads the newest clear back, and any reading with `tamper: true` taken at or after it means the node is still held. No node change.

## Rejected options

- An arm counter in the node's flash, sent in every reading, so the server sees each re-arm (option 2) (Andrew), not chosen now: it needs a firmware and schema change, and the flash buffer from the node's outage work already resends most readings taken while offline, so a tamper rarely goes unseen. It can be its own ticket later.

## Consequences

- Clearing a hold is a manual step: an operator checks the node, runs `clear-tamper`, then restarts the server, which reads clears only at start, as with `reset-node` (`server/README.md`).
- A tamper that trips and is re-armed between two readings (5 s) never reaches the server; option 2 would catch it.
- A held node's acks say `tamper`, so its green REF OK LED stays off, and the drone altitude falls back to the drone's own height until the clear.
