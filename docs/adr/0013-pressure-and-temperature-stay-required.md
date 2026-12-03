# ADR 0013: Pressure and temperature stay required; the node skips a reading it cannot take

- Status: Accepted
- Date: 2026-11-12
- Decided by: giuseppi

## Context

On 2026-11-12 the node refused to send a reading when the BMP280 gave no usable pressure or temperature, because `docs/data-schema.md` (Reading) has no null for `p_hpa` or `temp_c`. Should the schema allow null there? The node already stops at boot without a BMP280, so this is a fault mid-run, such as a loose wire.

## Decision

- `p_hpa` and `temp_c` stay required numbers. A reading the node cannot take is not sent.
- Node: a skipped reading still uses its `seq` number, so it shows as missed. Each skip prints one `ERROR:` line naming the field, why, and how many were skipped this boot, and the OLED shows `NO REF`.
- Server: a `seq` gap within one boot is logged with the node, boot, missing range and count. `server/README.md` (Why is a node stale) tells a skip from a reboot, an outage or a node that is off.

## Rejected options

- Allow null: the tamper flag would still come through a sensor fault, but every consumer (checks, node state, InfluxDB, dashboard, drone side) would need a missing-pressure case, and a missed one could use a stale or zero reference while showing REF OK.
- A separate fault topic or field: a schema and broker rule change for a rare fault.

## Consequences

- During a sensor fault the node shows as stale, not tamper, and the drone falls back to its own height (ADR 0007).
- The node's serial log was not saved on the 72 h run, so the server's gap log is how its 7 missed readings were found (`docs/test-plan.md`).
