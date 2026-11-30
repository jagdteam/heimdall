# ADR 0006: The server holds a tamper until an operator clears it

- Status: Accepted (giuseppi accepted it in review of the pull request).
- Date: 2026-11-23
- Decided by: Andrew

## Context

A short press on the node's button re-arms it and a 3 s hold disarms it; both set `tamper` back to `false` (`node/README.md`, Arm, disarm, tamper). The server's node state looked only at the newest reading, so after a tamper one press made the node `ok` again, erasing the evidence.

## Decision

From the first accepted reading with `tamper: true`, the server holds the node `tamper` until an operator runs `clear-tamper NODE --reason TEXT`, which writes a `node_tamper_clear` point with the reason and the operator's login on that machine. The command refuses a node the server has no key for, so a typo such as `node-1` clears nothing. A re-arm, a disarm, a restart, or `reset-node` does not end the hold. At start and at every 5 s state tick the server reads the newest clear back, and any reading with `tamper: true` taken at or after it means the node is still held. No node change.

## Rejected options

- An arm counter in the node's flash, sent in every reading, so the server sees each re-arm (option 2) (Andrew), not chosen now: it needs a firmware and schema change, and the flash buffer from the node's outage work already resends most readings taken while offline, so a tamper rarely goes unseen. It can be its own ticket later.

## Consequences

- Clearing a hold is a manual step: an operator checks the node and runs `clear-tamper` (`server/README.md`). A running server takes the clear up at its next state tick, within 5 s; no restart.
- Known limit, documented rather than handled: the clear is stamped by the server clock and a reading by the node clock (NTP). A reading taken before the clear but stamped at or after it, because the node clock runs ahead, holds the node again; that fails safe, and the operator clears again. The other way, a tamper in the first moments after a clear, stamped before it because the node clock runs behind, does not start a hold. Both need the clocks apart by about as long as between the clear and the reading, which NTP keeps well under a second, and the operator clears only after checking and re-arming the node. Comparing by the server's receive time instead would need a new stored field and would not hold for buffered readings, so it was not chosen.
- A tamper that trips and is re-armed between two readings (5 s) never reaches the server; option 2 would catch it.
- A held node's acks say `tamper`, so its green REF OK LED stays off, and the drone altitude falls back to the drone's own height until the clear.
