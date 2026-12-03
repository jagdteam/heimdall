# ADR 0014: The ATECC608A is locked with its factory layout

- Status: Accepted
- Date: 2026-11-13
- Decided by: Johnny

## Context

The node signs every reading with the kit's only ATECC608A (ADR 0004). Its config and data locks are permanent and chip-wide, so a mistake means a new chip. The chip came with Microchip's factory configuration, whose slot 0 is already the P-256 signing key the data schema needs.

## Decision

Carried out at the bench on 2026-11-13 (`node/README.md`, ATECC608A slot layout):

- Lock both zones with the factory configuration unchanged.
- Leave slot 0's own lock off until the end of the class, so its key can still be replaced.
- Use Microchip's CryptoAuthLib v3.8.0, copied unmodified, with our own I2C layer (`node/lib/atecc_hal/`).
- Commit the public key as `keys/node-01.pub`; it is not a secret, and the private key cannot leave the chip.

## Rejected options

- A custom slot layout: more chances to lock a wrong byte, for nothing Heimdall needs.
- Sealing slot 0 now: a bad key could never be replaced during development.
- ArduinoECCX08: its only lock locks both zones at once with no CRC check, and it cannot lock one slot.
- A community PlatformIO repack of CryptoAuthLib: it changes upstream files, and its source is gone.
- CryptoAuthLib v3.9.0: one week old, with fixes only for parts we do not use.
- The public key out of git: a fresh clone's server would refuse to start.

## Consequences

- Slots 3 to 7 and 15 stay empty for good; slots 1 and 2 are spare keys, and 8 to 14 open storage.
- While slot 0 is not sealed, anyone holding the board can replace its key. That breaks every signature but cannot forge one. Flashing other firmware is a separate risk (`docs/threat-model.md`).
- Sealing slot 0 (Lock mode `0x02`) needs a small addition to `node/provision/`.
