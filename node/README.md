# node

Firmware for the graded device: an ESP32 DevKit V1 from the class kit with a BMP280 (pressure, temperature), an MPU-6050 (tilt), an ATECC608A (signing), an SSD1306 OLED, three LEDs, a buzzer, and a button. Built with PlatformIO on the Arduino framework.

Here now:

- `platformio.ini`: two environments. `esp32` builds and flashes the firmware; `native` runs the host-side unit tests on your computer.
- `include/pins.h`: every pin the node uses, one comment per pin, taken from the team brain's kit pinout.
- `src/`: `ReadingSigner` signs each reading body inside the ATECC608A; `main.cpp` prints one reading every 5 s, shows it on the OLED, and runs the arm button; `PressureSensor` wraps the BMP280 (0x76) and `TiltSensor` wraps the MPU-6050 (0x68), both on I2C D21/D22; `ArmState` saves the arm record (armed, tamper and the gravity reference) in flash as one block.
- `lib/tilt_math/` and `lib/button_tracker/`: the tilt, jolt and tamper math and the button press logic, free of Arduino code so they are tested on the host; `test/` holds their tests.
- `lib/reference_averager/` and `lib/tamper_detector/`: the mean of the accelerometer samples taken at arming, and the rule that a jolt trips at once but a tilt must last 0.5 s; both free of Arduino code and tested on the host.
- `lib/arm_record/` and `lib/arm_sequence/`: the arm record as 15 bytes, and the arming sequence and tamper rules (press, hold, boot check, sensor lost) in one class; both free of Arduino code and tested on the host.
- `lib/banner_art/`: the HEIMDALL banner art (block letters, colors, pixel glyphs), free of Arduino code and tested on the host; `SerialBanner` animates it on serial and `OledDisplay` on the OLED at boot.
- `lib/alarm_pattern/`: the tamper alarm beep timing, free of Arduino code and tested on the host.
- `lib/reading_range/`: marks a pressure or temperature outside the BMP280's measuring range as unknown (NAN), free of Arduino code and tested on the host.
- `lib/ack_check/` and `lib/sha256/`: the server's ack checked end to end (shape, fixed header, ES256 signature with SHA-256 and micro-ecc, the body's exact layout, node, boot, seq window and state) and which ack REF OK holds, free of Arduino code and tested on the host with the schema's test vector; `RefStatus` drives the green LED and the REF line with them. `ArmEvents` prints each arm event and saves the arm record.
- `lib/reading_format/`: turns a reading into text for the OLED (`--` when unknown), free of Arduino code and tested on the host; `OledDisplay` shows the live readings with it.
- `lib/cryptoauthlib/`: Microchip's CryptoAuthLib v3.8.0, the part the node uses, copied unmodified (`HEIMDALL.md` there says from where and how to check it); `lib/atecc_hal/` connects it to the ATECC608A over the same I2C bus as the sensors.
- `provision/`: the one-time program that locks the ATECC608A and makes its signing key (see its README and "ATECC608A slot layout" below). It is a separate PlatformIO project, never part of the firmware.
- `include/secrets.example.h`: the template for the node's Wi-Fi and MQTT credentials. Copy it to `include/secrets.h`, which git ignores, and put the real values there.

Filled in by step:

- Step 2 (done): `platformio.ini`; BMP280 and then MPU-6050 readings printed over serial; the arm button and a tamper flag that stays set until re-armed, saved in flash; one header that holds every pin, with one comment per pin.
- Step 3 (done, bench test passed 2026-11-13): the boot counter in flash, Wi-Fi and NTP time; each reading published in the format of `docs/data-schema.md` to the MQTT broker over TLS at QoS 1, unsigned until step 4; the broker's CA certificate, which is public, built in from `infra/certs/ca.crt` (see Publishing to the broker below).
- Step 4 (done, bench test passed 2026-11-14): every reading signed by the ATECC608A (ECDSA P-256), with a private key made inside the chip that never leaves it. Done: the chip is locked and slot 0's key made (`keys/node-01.pub`); the firmware signs every reading (see Signing each reading below), and the server accepts them against `keys/node-01.pub` and drops one with a changed character as `bad_signature`.
- Step 5: the OLED and LEDs show the server's ack, and the tamper alarm sounds the buzzer and lights an LED (part of the vertical slice).
- Step 6: flash buffer during outages, reconnect, watchdog.

## Build, test, and flash

You need PlatformIO: the VS Code extension, or PlatformIO Core on the command line. On Windows the board's USB chip needs the Silicon Labs CP210x driver; with it, the board shows up as "Silicon Labs CP210x USB to UART Bridge (COMn)". The native tests need a host C++ compiler (gcc or clang) on your PATH.

Run every command from this `node/` folder:

```
pio test -e native                         # host-side unit tests; each prints PASSED or FAILED
pio run -e esp32                           # build the firmware
pio run -e esp32 -t upload                 # build and flash; add --upload-port COMn if more than one port is found
pio device monitor                         # watch the output at 115200 baud; Ctrl+C to quit
```

At boot a colored HEIMDALL banner prints first and the OLED shows a splash, then pressure (hPa), temperature (C), the REF line (REF OK below) and a status row (`UNARMED`, `ARMING`, `ARMED` or `TAMPER`), refreshed every 5 s, at once on arm, disarm and tamper, and whenever the REF line changes. Tilt is on the serial line only. The OLED is on SPI, which gives no reply, so the node cannot tell whether a screen is plugged in: without one it keeps running and the screen simply stays blank. After that, one line every 5 s:

```
heimdall node: sensors ready
p_hpa=1011.534 temp_c=26.25 tilt_deg=null armed=false tamper=false
```

After a short press it prints `ARMING`, about 1.5 s later `ARMED`, and the lines then read `tilt_deg=0.3 armed=true tamper=false`.

Indoors the pressure reads about 1000 to 1025 hPa. The temperature reads a few degrees warm because the board heats the sensor. While armed, `tilt_deg` is the angle between gravity now and at arming; it is `null` while not armed. If a sensor does not answer at boot, the node prints `ERROR:` with the sensor's name every 5 s instead. If the BMP280 gives a pressure or temperature outside what it can measure (300 to 1100 hPa, -40 to 85 C), for example after it drops off the bus, the node prints a `WARNING:` line, the serial value reads `nan`, and the OLED shows `--`.

## Arm, disarm, tamper

The button on D32 controls tamper detection:

- Short press (released before 3 s): arms the node, then hands off. The node prints `ARMING`, waits 1 s for the board to settle, averages 0.5 s of readings (25 samples) as the gravity reference, then prints `ARMED`. On an armed node it re-arms the same way (`REARMED`) and `tamper` goes back to `false`. Tamper checks pause while `ARMING`, and from the button's first contact until 30 ms after its release settles (a press can read up to 1.8 g at the click, and every press ends in a re-arm or a disarm anyway). Holding the button for 3 s during `ARMING` cancels it and disarms.
- Hold for 3 s: disarms (`armed=false`, `tamper=false`). It fires once when the hold reaches 3 s, and the release does nothing. The serial line says `DISARMED`.
- Tamper turns `true` when the board stays more than 5 degrees from the reference for 0.5 s, or its acceleration differs from the reference by more than 0.5 g (a jolt trips at once). The serial line says `TAMPER: <why> (angle 12.3 deg, jolt 0.04 g)`, with the values that tripped it. It stays `true` until a re-arm or a disarm.
- Sensor lost: if the MPU-6050 gives 25 failed reads in a row (0.5 s) while armed, tamper turns `true` and the serial line says `TAMPER: MPU-6050 lost (25 failed reads in a row)`. At boot, an armed node that gets no reading prints `WARNING: MPU-6050 gave no reading; boot tamper check skipped`.
- The OLED status row shows `UNARMED`, `ARMING`, `ARMED` or `TAMPER`.

Why these numbers:

- 5 degrees, held for 0.5 s: the MPU-6050 noise is well under 1 degree, so 5 degrees catches any pick-up or knock-over without tripping on noise. The 0.5 s hold, the 1 s settle and the averaged reference exist because pressing the button on the breadboard shakes the board: single samples were measured swinging up to 69 degrees and 1.8 g, which tripped tamper right after arming.
- 0.5 g: catches a lift or a hit, but not someone typing on the same desk. The jolt is measured against the size of the reading at arming, because this sensor reads about 0.84 g at rest instead of 1 g.

The node checks every 20 ms while armed. Armed, tamper and the reference are saved in flash (NVS) as one 15-byte block under the key `state`, so a power cut cannot leave them out of step, and only when the block changes, to spare the flash. If flash cannot be opened or read, or a save fails, the node prints an `ERROR:` line and fails closed: tamper is set (in RAM too) until the next re-arm or disarm.

After updating from an older build, re-arm once: the old per-value flash keys are not read, so the node boots disarmed.

The saved state survives a reboot: at boot an armed node averages 0.5 s of readings and sets `tamper` if the mean is more than 5 degrees from the reference, meaning it was moved more than 5 degrees while off.

## Boot counter, Wi-Fi, clock and the reading body

- Boot counter: each boot adds 1 to a count saved in flash under the key `boot` (namespace `heimdall`). It goes in every reading body so the server can tell a reboot from a gap. If flash cannot be updated the node prints `ERROR: could not update the boot counter in flash` and the OLED status reads `FLASH ERR`.
- Wi-Fi and the clock start in the background, so tamper checks every 20 ms never wait on the network. The serial lines are `WIFI: connected <ip>`, `WIFI: lost` (once per change) and `TIME: set` (the first time the clock reads 2026-01-01 or later). The network is `WIFI_SSID` in `include/secrets.h`.
- The network must be 2.4 GHz with WPA2-Personal security. On a phone hotspot set to mixed WPA2/WPA3, the ESP32 often fails to join (failure reasons 39 and 49) and never recovers; WPA2 only joins within seconds.
- While Wi-Fi is down the node retries the join every 8 s and prints `WARNING: Wi-Fi join failed, reason <n>` each time the reason changes (ESP-IDF `wifi_err_reason_t` codes).
- A missing `include/secrets.h` still builds: the node uses the placeholder values from `secrets.example.h`, prints `WARNING: include/secrets.h missing; using placeholder Wi-Fi, will not connect`, and never joins Wi-Fi.
- Once the clock is set, each 5 s reading also prints `BODY: <json>`, the body of `docs/data-schema.md` (boot, seq, ts, up_ms and the readings). `seq` starts at 0 at the first reading after the clock is set and goes up by 1 per reading taken. Before the clock is set there is no `BODY:` line.
- If the pressure or temperature is unusable, the reading is skipped (decision 0017 in the team brain): it still uses its seq, so the server sees a gap, and the node prints one line naming each bad field, why, the raw value, and the skips this boot, for example `ERROR: reading seq=7 skipped: p_hpa out of range (read 0.00, BMP280 range 300 to 1100); 3 skipped this boot` or `... temp_c no value from the BMP280; ...`. The OLED status reads `NO REF` until a reading succeeds. The status priority is ARMING, TAMPER, FLASH ERR, NO REF, then ARMED or UNARMED.
- `lib/reading_skip/`: the skip rules above (which field, why, the seq a skip uses, the count per boot) and the ERROR line, free of Arduino code and tested on the host.
- If the boot counter could not be written, readings are packed but not queued or published: each would carry boot 0, which the server drops as a replay. The node prints `ERROR: reading seq=<n> not queued: the boot counter in flash failed` instead.
- `lib/inflight/`: the rule that only one publish waits for its ack at a time (35 s timeout, longer than esp-mqtt's own 30 s outbox expiry), free of Arduino code and tested on the host.

## Publishing to the broker (MQTT over TLS)

- Each reading body goes to `heimdall/v1/node/node-01/reading` at QoS 1 over TLS (`mqtts://MQTT_HOST:MQTT_PORT`), logged in as `MQTT_USERNAME` with client id `node-01`. Host, port and login come from `include/secrets.h`.
- The client is ESP-IDF's esp-mqtt, which runs in its own task; readings are queued with `esp_mqtt_client_enqueue`, so the 20 ms tamper loop never waits on the network. The client starts once Wi-Fi is up and reconnects on its own.
- One reading waits for its PUBACK at a time. The serial lines are `MQTT: connected`, `MQTT: lost`, `SENT: seq=<n> msg=<id>` and `PUBACK: msg=<id>`. Every signed reading goes through the flash queue first (next section), so a reading taken while the broker is down or the last one still waits for its PUBACK is kept, not lost.
- The broker's CA certificate: `scripts/ca_header.py` runs before every build and writes `include/broker_ca.h` (gitignored) from `../infra/certs/ca.crt`, the CA that `infra/make-certs.sh` made on this machine. Set `HEIMDALL_CA_FILE` to build with another CA file (the wrong-CA test). With no CA file the build still works, and the node prints `ERROR: no broker CA ...` and never connects: it never talks to a broker it has not checked.
- The broker's certificate must name `MQTT_HOST` as a DNS name. arduino-esp32 2.0.17 ships mbedtls 2.28, which ignores IP addresses in a certificate, so connecting by IP fails the name check unless the certificate also lists that IP as a DNS name. Run `infra/make-certs.sh` with the laptop's mDNS name (for example `my-laptop.local`) and set `MQTT_HOST` to it.
- The mDNS name is the computer's name plus `.local`, but Windows answers only to it in lower case with each `_` turned into `-`: a PC named `My_Laptop` is `my-laptop.local`. On the 2026-11-13 bench the hotspot was set to Private in Windows; Public was not tried with the right name. The node finds the name itself (lwIP sends a one-shot mDNS query), so no code is needed for it.
- Broker errors print once each in plain words: a refused login, a certificate not signed by our CA, or a certificate that does not name `MQTT_HOST`.

## The reading queue (HMDL-37)

- Every signed reading is written to flash first, online or not, and sent from there oldest first. One reading is in flight at a time; it is marked sent in flash only when its PUBACK arrives, so a reboot or a lost connection never loses it. After a reconnect (or a missed PUBACK) the same reading is sent again; the server counts that as a duplicate, which is normal.
- The store is the unused `spiffs` partition, used raw (no file system, no partition table change): 352 sectors of 12 slots, 4,224 slots, about 5.9 h of readings at one every 5 s. The node prints the real count once at boot. The code is `src/flash_slot_store.*` (the flash) and `src/reading_sender.*` (the sending); the queue rules are in `lib/reading_queue/`.
- When the buffer is full the oldest sector (12 readings) is erased to make room, and the node prints `WARNING: buffer full, dropped <n> oldest readings (boot=<b> seq <first>..<last>)`. The server sees the gap in seq.
- Serial lines: `QUEUE: <n> waiting, <d> damaged skipped` at boot (plus `WARNING: skipped <d> damaged slots at boot` when d is more than 0), `QUEUED: seq=<n> slot=<i> waiting=<k>`, `SENT: seq=<n> msg=<id>`, `PUBACK: msg=<id>`. `ERROR: reading ... not queued` means the body was too long or the flash refused the write.

## Wi-Fi rejoin and the watchdog (HMDL-37)

- When Wi-Fi drops, the node rejoins 1 s later, then waits 2, 4, 8, 16, 32 and at most 60 s between tries, and goes back to 1 s once it is connected. Each try prints `WIFI: retry in <s> s` when it is scheduled. Nothing waits for the network, so readings keep being taken and queued every 5 s while Wi-Fi is down.
- The Arduino loop task runs under a 15 s task watchdog and feeds it once per loop pass. A hung loop reboots the board, and the boot counter goes up by one. A halt on a missing sensor does not reboot: it keeps feeding the watchdog.
- Every boot prints the reason for the last reset once, such as `BOOT: reset reason power_on` or `BOOT: reset reason task_wdt`.
- To test the watchdog on the bench, flash `env:esp32_hangtest` (`pio run -e esp32_hangtest -t upload`), type `HANG` and Enter in the serial monitor, and expect a reboot about 15 s later that prints `BOOT: reset reason task_wdt`. The normal `env:esp32` build has no `HANG` command and reads no serial input. Do not leave the hangtest build on a node that is kept.

## Signing each reading (step 4)

- Every body goes out as a compact JWS (ES256), exactly as `docs/data-schema.md` (Signing) says: `eyJhbGciOiJFUzI1NiJ9.` + base64url(body) is the signing input, the ESP32 hashes it with SHA-256 (mbedtls), the ATECC608A signs that digest with slot 0's key (`atcab_sign`), and `lib/jws` appends `.` + base64url(r || s). The server checks it against `keys/node-01.pub`.
- Every reading is signed once, when it is taken, and queued with its signature, so the chip signs at most once every 5 s.
- The chip's signing time was 99 to 102 ms on the 2026-11-14 bench (the SENT line no longer prints it, since signing now happens when the reading is queued). The loop waits for it, so the 20 ms tamper check runs late by that much once per reading; the 0.5 s tilt hold is not affected.
- The first MPU-6050 read after a chip command is wrong: Z reads about 3.3 instead of 8.2 m/s^2 once the chip has been idle for a few seconds, and the next read is right (2026-11-16 bench, 12 of 12 times). Fed to the tamper check it counted as a 0.58 g jolt, so an armed node tripped tamper on every signed reading. The node now reads the MPU-6050 once and throws the result away after each chip command (`TiltSensor::discardSample`); the cause on the shared I2C bus is not known yet.
- Nothing goes out unsigned. If the chip does not answer at boot the node prints `ERROR: ATECC608A not answering at 0x60 (status <n>); readings will not be sent`, and each reading then prints `ERROR: reading seq=<n> not sent: <why>` (the chip did not start, refused to sign, or the message did not fit).

## ATECC608A slot layout (step 4)

Status: locked on 2026-11-13 (config zone 16:18, data zone 16:22), with this layout unchanged; slot 0 is not locked by itself. Slot 0's public key is `keys/node-01.pub`. The chip is at I2C 0x60 and was read on 2026-11-12 with a read-only probe (Wake, Read, Sleep only): ATECC608A, RevNum `00 00 60 02`, both zones unlocked (bytes 86 and 87 are `55`), no slot locked (bytes 88 and 89 are `FF FF`), Microchip's factory configuration.

The kit has one ATECC608A ([ADR 0004](../docs/adr/0004-sign-payloads-with-atecc608a.md)), and two of the three locks below can never be undone, so this layout was signed off before any lock (Johnny, 2026-11-13).

### The plan: lock the factory configuration unchanged

We keep every one of the 128 configuration bytes exactly as the chip shipped. Slot 0 already is the signing key the schema needs, and the factory rules keep the other slots as open as they can be.

| Lock | What it freezes | Undo? | Plan |
|---|---|---|---|
| Config lock (byte 87) | All 128 configuration bytes, so every slot's rules | Never | Lock with Lock mode `0x00`, which makes the chip check a CRC-16 of the 128 bytes we reviewed and refuse on any difference |
| Data lock (byte 86) | Turns the slot rules on for good; before it, the rules are not enforced | Never | Lock only after slot 0's key exists, `keys/node-01.pub` is saved, and a test signature verifies off the device |
| Slot 0's own lock (SlotLocked bit 0) | Stops GenKey from ever replacing slot 0's key | Never | Off until the end of the class, so the key can still be replaced; then lock with Lock mode `0x02` |

### Slots after both locks

| Slot | SlotConfig | KeyConfig | Rules after both locks | Use |
|---|---|---|---|---|
| 0 | `2083` | `0033` | P-256 private key, never readable. Made inside the chip by GenKey, which stays allowed (so the key can be replaced until slot 0's own lock). No PrivWrite (no key loaded from outside). Signs an outside 32-byte digest and internal messages. No ECDH. The public key can be recomputed at any time (GenKey mode `0x00`). | The node's signing key |
| 1 | `2087` | `0033` | Same as slot 0, plus ECDH with the shared secret given back in clear | Spare key |
| 2 | `208F` | `0033` | Same as slot 0, plus ECDH with the shared secret written into slot 3 | Spare key |
| 3 | `8FC4` | `001C` | Not a key slot. Never writable after the data lock; readable only encrypted | Unused |
| 4, 5 | `8F8F` | `001C` | Not a key slot. Never readable, never writable after the data lock | Unused |
| 6 | `8F9F` | `001C` | As 4 and 5 | Unused |
| 7, 15 | `8FAF` | `001C` | As 4 and 5, plus limited use | Unused |
| 8 to 14 | `0000` | `003C` | Open storage: anyone on the I2C bus can read and write it in clear. Each can get its own lock later | Spare, public data only |

Slots 3 to 7 and 15 can be written once between the config lock and the data lock. We leave them empty; Heimdall does not need them.

Other configuration bytes, all unchanged from the factory: I2C address byte `C0` (0x60); ChipMode `00` (1 s watchdog, normal clock); Counter0 and Counter1 at their factory start; UseLock, VolatileKeyPermission, SecureBoot, KDF, ChipOptions and X509format all `00` (off); CountMatch `00` (off).

### Full configuration (128 bytes, offsets in decimal)

```
000: 01 23 F8 56 00 00 60 02 F1 AE 39 33 EE C1 51 00
016: C0 00 00 00 83 20 87 20 8F 20 C4 8F 8F 8F 8F 8F
032: 9F 8F AF 8F 00 00 00 00 00 00 00 00 00 00 00 00
048: 00 00 AF 8F FF FF FF FF 00 00 00 00 FF FF FF FF
064: 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
080: 00 00 00 00 00 00 55 55 FF FF 00 00 00 00 00 00
096: 33 00 33 00 33 00 1C 00 1C 00 1C 00 1C 00 1C 00
112: 3C 00 3C 00 3C 00 3C 00 3C 00 3C 00 3C 00 1C 00
```

Each SlotConfig and KeyConfig is two bytes, little-endian: slot 0's SlotConfig is bytes 20 and 21 (`83 20`), so `0x2083`.

### How each value was decoded

- SlotConfig bits: ReadKey 0 to 3, NoMac 4, LimitedUse 5, EncryptRead 6, IsSecret 7, WriteKey 8 to 11, WriteConfig 12 to 15. For a private key slot, ReadKey means: bit 0 outside signatures, bit 1 internal signatures, bit 2 ECDH, bit 3 ECDH secret into slot N+1. WriteConfig `001x` and `1xxx` mean never written by Write; for a private key slot, WriteConfig bit 13 allows GenKey and bit 14 allows PrivWrite.
- KeyConfig bits: Private 0, PubInfo 1, KeyType 2 to 4 (4 is P-256, 7 is not a key), Lockable 5, ReqRandom 6, ReqAuth 7, AuthKey 8 to 11, PersistentDisable 12, RFU 13, X509id 14 and 15.
- Sources: the public ATECC508A full datasheet (tables 2-5 to 2-14, sections 9.7, 9.10, 9.18, 9.21), which shares this layout; Microchip's full ATECC608A datasheet is under NDA. CryptoAuthLib's `lib/calib/calib_device.h` (`ATCA_SLOT_CONFIG_*`, `ATCA_KEY_CONFIG_*`) and `python/cryptoauthlib/device.py` for the bit positions and the 608A-only fields.
- One open point: CryptoAuthLib's `ATCA_SLOT_CONFIG_GEN_KEY_SHIFT` is 8, while the datasheet puts GenKey at bit 13. We follow the datasheet. Arduino's ArduinoECCX08 locks both zones with this same slot 0 value (`83 20`, `ECCX08DefaultTLSConfig.h`) and only then makes a key in that slot (`ECCX08CSR` example, `generatePrivateKey`), which works only with bit 13. Making the first key does not depend on it, since GenKey runs before the data lock; replacing the key after the data lock does.

## REF OK

The node subscribes to `heimdall/v1/node/node-01/ack` at QoS 0 on every connect, the only topic it subscribes to, and acts on nothing else from the broker. Each ack is checked against `keys/server.pub`, which `scripts/server_key_header.py` turns into `include/server_key.h` (gitignored) before each build; a missing or malformed key stops the build.

- The green LED (D15) and `REF OK` on the OLED are on only while the newest valid ack is for node-01 and this boot, its seq is at most 2 behind the seq of the last reading taken (its own reading and the next two), and its state is `ok` (`docs/data-schema.md`, Ack). A reading every 5 s means REF OK goes off 10 to 15 s after the server stops confirming, so a dead server or broker shows within 15 s, while one lost ack (QoS 0) does not flicker the LED.
- While a current ack has another state, the REF line shows it in capitals, such as `STALE` or `REJECTING`, and the LED stays off. With no current ack it reads `NO ACK`.
- Serial lines: `ACK: boot=<b> seq=<n> state=<state> verify_ms=<ms>` for each valid ack (the signature check runs on the loop task, so verify_ms is how long tamper sampling waits), `REF: <line>` on each change, and `WARNING: ack refused: signature does not match keys/server.pub` or `... not a well-formed ack` for a bad one.
- The signature is checked with micro-ecc (`kmackay/micro-ecc@1.0.0`) and our own SHA-256 in `lib/sha256/`, tested against the NIST FIPS 180-4 example values, so the laptop tests run the same code as the board.
- The check takes about 114 ms on the board (`verify_ms` 136 to 139 ms with the parsing and printing, 2026-11-16 bench) and runs on the loop task, so tamper sampling pauses that long once per ack, every 5 s, like the ~100 ms chip signing. A tilt must last 0.5 s, so none is missed; only a jolt shorter than 0.1 s inside that window could be. mbedtls on the ESP32 took 735 ms for the same check (no hardware help for ECDSA verify), so micro-ecc stays.

## Tamper alarm

The orange LED (D2) is on for as long as tamper is true, until a re-arm or a disarm. When tamper trips, the passive buzzer (D27) beeps for 30 s, 200 ms on and 200 ms off, then stays quiet, so a tamper is heard without the alarm running on until the battery is flat. A re-arm or disarm stops it at once. A tamper found at boot (moved while powered off) beeps too. A tamper saved before a reboot lights the LED at boot but does not beep again. If the buzzer is quiet, adjust `kAlarmToneHz` (2700 Hz) in `src/tamper_alarm.cpp` on the board.
