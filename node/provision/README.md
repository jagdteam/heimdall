# provision

The one-time program that sets up node-01's ATECC608A (HMDL-29): it locks the config zone, makes slot 0's signing key and locks the data zone. It is not part of the node firmware, and two of its commands can never be undone on our only chip. Run it only with the chip's owner at the bench. The layout it locks is in `../README.md`, "ATECC608A slot layout".

## What it does at boot

Nothing permanent. It prints the chip's serial number, both lock states, whether all 128 config bytes match the reviewed layout, and the config CRC next to the reviewed `486A`, then waits for commands.

## Commands

Type each line exactly, in capitals, at the serial monitor (115200 baud, newline at the end). The program re-reads the chip before every command and refuses unless the chip is in the state that step expects.

| Command | Permanent? | Does |
|---|---|---|
| `STATUS` | no | prints the state again |
| `LOCK CONFIG 0123F856F1AE3933EE` | **yes** | locks the config zone; the chip itself refuses unless its config gives CRC `486A` |
| `GENKEY 0123F856F1AE3933EE` | replaces slot 0's key | makes a new private key inside the chip and prints its public key as hex and PEM |
| `PUBKEY` | no | prints slot 0's public key again |
| `SIGN TEST` | no | signs a test body with slot 0, verifies it on the ESP32, and prints the JWS and the time it took |
| `LOCK DATA 0123F856F1AE3933EE <8 hex>` | **yes** | locks the data zone; `<8 hex>` is the first 8 hex digits of the public key, which proves it was saved; needs a SIGN TEST with that key in this boot |

There is no command to write the config (the layout is the factory one) or to lock slot 0 by itself (that waits for the end of the class).

## At the bench

From this folder, with the board on COMn:

```
pio run -t upload --upload-port COMn
pio device monitor
```

1. Check the boot report: serial `0123F856F1AE3933EE`, both zones open, config matches, CRC `486A` same.
2. `LOCK CONFIG 0123F856F1AE3933EE`. Expect status 0 and "config zone is LOCKED".
3. `GENKEY 0123F856F1AE3933EE`. If it prints `STOP`, stop here and do not lock the data zone. Otherwise save the PEM lines, from BEGIN to END, as `keys/node-01.pub` at the repo root.
4. `SIGN TEST`. The program checks the signature itself on the ESP32; also check it on the laptop: `python node/provision/verify.py keys/node-01.pub <the JWS line>` (needs the `cryptography` package). Expect `OK` from both. LOCK DATA is refused until a SIGN TEST with the current key verifies in this boot. If the chip refuses to sign before the data lock, LOCK DATA is allowed, and the signature is tested after step 5.
5. `LOCK DATA 0123F856F1AE3933EE <first 8 hex of the PUBKEY line>`. Expect status 0, "data zone is LOCKED" and "public key after the lock is the SAME".
6. `SIGN TEST` again and verify it on the laptop. Then flash the node firmware back.

If a signature never verifies after step 5, run `GENKEY` again: slot 0 can make a new key until it is locked by itself. Save the new public key over `keys/node-01.pub`, since the old one no longer matches.
