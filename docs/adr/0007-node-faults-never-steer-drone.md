# ADR 0007: The node's faults never steer the drone

- Status: Accepted
- Date: 2026-11-09
- Decided by: giuseppi

## Context

The drone demo uses the node for the drone's true height and as home. The Tello keeps itself level and flies safely without the node. `docs/data-schema.md` (Node state) already defines the server's node state and its fallback to the drone's own height. What the drone does when the node is not `ok` was still open.

## Decision

- The drone side follows the server's node state as the data schema defines it: `stale` after 15 s with no reading, `rejecting` for 60 s after a dropped message, `tamper` until an operator clears it (ADR 0006). In any state but `ok` the height shows as not corrected.
- `tamper` also turns off flying home, since home may have moved; the pilot lands by hand.
- `rejecting` and `tamper` show plainly on the laptop's screens.
- The node never makes the drone land, hover or move.

## Rejected options

- Land or hover by itself when the node fails: a new automatic control path to attack, for a fault that does not make flight unsafe.
- The laptop working out its own node state and correction: it duplicates the server and can disagree with it.
- Keeping the last good correction for 30 s after `stale`: it contradicts the schema.
- Ignoring the node state: wrong heights on screen, and a flight home to where the node used to be.

## Consequences

- The server alone does the correction. The dashboard draws an uncorrected height in orange as "Not corrected" (`dashboard/README.md`).
- The server's feed of node state and corrected height to the laptop is step 7 (HMDL-16), not merged.
