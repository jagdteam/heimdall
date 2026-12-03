# ADR 0010: The node reaches its broker by a DNS name in the certificate

- Status: Accepted
- Date: 2026-11-13
- Decided by: Johnny (giuseppi agreed to Johnny running his own broker)

## Context

The bench on 2026-11-12 and 2026-11-13 changed how ADR 0009 works:

- On an Android hotspot in mixed WPA2/WPA3 mode the ESP32 failed to join (reasons 39, 49 and 205). On WPA2-Personal only, it joined 9 times out of 9.
- arduino-esp32 2.0.17 ships mbedtls 2.28, which ignores IP addresses in a certificate and matches only DNS names, so a certificate made for an IP fails the node's name check.
- The only broker ran on Andrew's Mac, which was not always at the bench.

## Decision

- The hotspot runs WPA2-Personal only (`node/README.md`).
- Each broker machine runs its own broker from `infra/` with its own CA. The node builds in the `infra/certs/ca.crt` of the machine that flashes it (`node/scripts/ca_header.py`).
- The node connects by the broker machine's DNS name, `<pc-name>.local`, which goes into the broker certificate and into `MQTT_HOST` in the gitignored `node/include/secrets.h`.
- The name check is never turned off quietly. If a DNS name cannot work, Johnny and giuseppi pick the fallback together.

## Rejected options

- Connect by IP: mbedtls 2.28 ignores IP names.
- Skip the name check: any machine with a certificate from our CA could pose as the broker.
- Mixed WPA2/WPA3: the ESP32 does not join reliably.
- Only Andrew's broker: node testing stops whenever his Mac is away.

## Consequences

- Windows answers mDNS only in lower case, with `-` for `_`, and esp-mqtt refuses `_` in a URI, so the node passes host and port separately (#28).
- Where the node and the broker sit on different subnets, `.local` does not resolve, so the broker machine's DNS name is used instead (`docs/runbook.md`).
