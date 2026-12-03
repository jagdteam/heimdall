# ADR 0009: The bench runs on a phone hotspot

- Status: Accepted; ADR 0010 changes how the node names the broker
- Date: 2026-11-11
- Decided by: giuseppi

## Context

Step 3 was the first time the real node published to the broker, and the vertical slice had to run live at Lab 5. The ESP32 cannot pass campus Wi-Fi sign-in pages, so it needs a network we control. The broker's TLS certificate must also name the address the node uses, or the node refuses the broker. `infra/make-certs.sh` adds a name and keeps the CA, so the node needs no new firmware when it changes.

## Decision

- The bench and the Lab 5 demo run on a phone hotspot, with WPA2 and a password, that the ESP32 and the broker machine both join.
- The broker machine's address on the hotspot goes into the broker certificate with `infra/make-certs.sh`; rerun it when the address changes.
- The hotspot's name and password live only in the gitignored `node/include/secrets.h`.

## Rejected options

- A travel router: the most stable, but it had to be bought (about $30) before anyone could test step 3.
- Home Wi-Fi: not available at Lab 5, so a second network would still be needed.
- Campus Wi-Fi: the ESP32 cannot pass its sign-in pages.

## Consequences

- The phone has to stay on and near the bench for every live run.
- A phone cannot stay a hotspot for 72 h, so the 72 h run used another network (`docs/runbook.md`, Flash and arm the node).
- The bench then showed the hotspot must be WPA2-Personal only and the certificate must name the broker by a DNS name: ADR 0010.
