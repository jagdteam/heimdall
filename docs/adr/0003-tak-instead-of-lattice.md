# ADR 0003: TAK instead of Lattice

- Status: Accepted
- Date: 2026-11-04
- Decided by: giuseppi

## Context

The ungraded drone demo shows the drone, the node, and detected people on a map. Anduril's Lattice SDK was considered, but using it needs access to its developer program. An application was sent on 2026-10-13 and had no reply by 2026-11-04.

## Decision

The demo uses a self-hosted TAK server: FreeTAKServer in Docker, on TCP port 8087. The demo publishes Cursor on Target events to it with pytak, and the map is viewed in iTAK (iOS) or ATAK-CIV (Android), both free. The publisher sits behind one interface, `publish(id, type, lat, lon, alt, meta)`, so a Lattice adapter can be added if access ever arrives. That adapter is not built unless asked for.

## Rejected options

- Lattice. Without a reply from the developer program there is no access to build on.

## Consequences

- The team runs and secures its own TAK server.
- The TAK server and publisher are built in step 7 of the order of work, after the vertical slice passes.
