# CryptoAuthLib, vendored

Microchip's CryptoAuthLib v3.8.0 (released 2026-05-15), from https://github.com/MicrochipTech/cryptoauthlib at tag `v3.8.0` (commit `6c80c15d6043bdbfe3aa591c78dcbc0dfe0d99b4`; the GitHub tag archive's SHA-256 was `8b74a84f0a0e2f20de2200cde4ce1ece2f98c6061a4aff76fdb9fabcb30d84d2` on 2026-11-13).

- `src/` holds unmodified files from the release's `lib/` folder: the top-level `*.c` and `*.h`, `calib/` (without its `cmake/` folder), the headers in `crypto/`, `atcacert/` and `host/` (headers only, which the core includes), and `hal/atca_hal.c`, `atca_hal.h`, `atca_start_config.h`, `atca_start_iface.h`. Everything else (PKCS#11, certificates, JWT, mbedtls, the other HALs) is left out. `library.json` compiles only the files the node links.
- `include/atca_config.h` and `library.json` are Heimdall's own. The chip is reached through `lib/atecc_hal`, a custom HAL on Arduino `Wire`.
- `license.txt` is Microchip's licence, which must ship with the source.

Why this copy: no official PlatformIO package exists, and the community one (`baracodadailyhealthtech/cryptoauthlib@3.7.6`) changes upstream files and has no public source. v3.9.0 (2026-11-05) was too new when this was picked. To check the copy, download the tag and `diff -r` its `lib/` against `src/`: the only differences are files left out.

Known: four `-Wincompatible-pointer-types` warnings in `hal/atca_hal.c` where the library stores the custom HAL callbacks, silenced in `library.json`. GCC 14 or newer makes this an error unless the flag stays.
