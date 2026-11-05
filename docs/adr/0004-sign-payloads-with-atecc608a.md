# ADR 0004: Sign payloads with the ATECC608A

- Status: Accepted
- Date: 2026-11-04
- Decided by: the team

## Context

The server takes the node's pressure as the reference for the drone's altitude and the ceiling alert, so it must be able to tell that each reading came from the node and was not changed on the way. The kit has an ATECC608A secure element at I2C address 0x60.

## Decision

The ATECC608A signs every payload, one every 5 s, with ECDSA P-256. The private key is generated inside the chip and never leaves it. The server verifies each signature against the node's public key, and drops and counts every message that is unsigned or has an invalid signature.

## Rejected options

The team never discussed these two; giuseppi rejected them, so each is marked "(giuseppi)".

- HMAC with a shared key (giuseppi). The key would sit readable in the ESP32's flash, and the server would hold the same key, so a leak on either side lets anyone forge readings.
- TLS only (giuseppi). TLS protects the link to the broker, but not who wrote a reading. Readings buffered in flash during an outage are replayed later and need their own proof.

## Consequences

- Locking the chip's configuration is permanent, and the kit has one chip, so it is done once, carefully, in step 4 of the order of work.
- Signing adds time to each 5 s cycle; step 4 measures how much.
- The node's public key must reach the server; step 4 produces it.
