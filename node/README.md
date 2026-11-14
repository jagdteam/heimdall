# node

Firmware for the graded device: an ESP32 DevKit V1 from the class kit with a BMP280 (pressure, temperature), an MPU-6050 (tilt), an ATECC608A (signing), an SSD1306 OLED, three LEDs, a buzzer, and a button. Built with PlatformIO on the Arduino framework.

Here now:

- `platformio.ini`: two environments. `esp32` builds and flashes the firmware; `native` runs the host-side unit tests on your computer.
- `include/pins.h`: every pin the node uses, one comment per pin, taken from the team brain's kit pinout.
- `src/`: `main.cpp` prints one reading every 5 s, shows it on the OLED, and runs the arm button; `PressureSensor` wraps the BMP280 (0x76) and `TiltSensor` wraps the MPU-6050 (0x68), both on I2C D21/D22; `ArmState` saves the arm record (armed, tamper and the gravity reference) in flash as one block.
- `lib/tilt_math/` and `lib/button_tracker/`: the tilt, jolt and tamper math and the button press logic, free of Arduino code so they are tested on the host; `test/` holds their tests.
- `lib/reference_averager/` and `lib/tamper_detector/`: the mean of the accelerometer samples taken at arming, and the rule that a jolt trips at once but a tilt must last 0.5 s; both free of Arduino code and tested on the host.
- `lib/arm_record/` and `lib/arm_sequence/`: the arm record as 15 bytes, and the arming sequence and tamper rules (press, hold, boot check, sensor lost) in one class; both free of Arduino code and tested on the host.
- `lib/banner_art/`: the HEIMDALL banner art (block letters, colors, pixel glyphs), free of Arduino code and tested on the host; `SerialBanner` animates it on serial and `OledDisplay` on the OLED at boot.
- `lib/reading_range/`: marks a pressure or temperature outside the BMP280's measuring range as unknown (NAN), free of Arduino code and tested on the host.
- `lib/reading_format/`: turns a reading into text for the OLED (`--` when unknown), free of Arduino code and tested on the host; `OledDisplay` shows the live readings with it.
- `include/secrets.example.h`: the template for the node's Wi-Fi and MQTT credentials. Copy it to `include/secrets.h`, which git ignores, and put the real values there.

Filled in by step:

- Step 2 (done): `platformio.ini`; BMP280 and then MPU-6050 readings printed over serial; the arm button and a tamper flag that stays set until re-armed, saved in flash; one header that holds every pin, with one comment per pin.
- Step 3 (done, bench test passed 2026-11-13): the boot counter in flash, Wi-Fi and NTP time; each reading published in the format of `docs/data-schema.md` to the MQTT broker over TLS at QoS 1, unsigned until step 4; the broker's CA certificate, which is public, built in from `infra/certs/ca.crt` (see Publishing to the broker below).
- Step 4: every reading signed by the ATECC608A (ECDSA P-256), with a private key made inside the chip that never leaves it.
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

At boot a colored HEIMDALL banner prints first and the OLED shows a splash, then pressure (hPa), temperature (C), tilt (deg, `--` while not armed) and a status row (`UNARMED`, `ARMING`, `ARMED` or `TAMPER`), refreshed every 5 s and at once on arm, disarm and tamper. The OLED is on SPI, which gives no reply, so the node cannot tell whether a screen is plugged in: without one it keeps running and the screen simply stays blank. After that, one line every 5 s:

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
- If the boot counter could not be written, readings are packed but not published: each would carry boot 0, which the server drops as a replay. The node prints `ERROR: reading seq=<n> not sent: the boot counter in flash failed` instead.
- `lib/inflight/`: the rule that only one publish waits for its ack at a time (35 s timeout, longer than esp-mqtt's own 30 s outbox expiry), free of Arduino code and tested on the host.

## Publishing to the broker (MQTT over TLS)

- Each reading body goes to `heimdall/v1/node/node-01/reading` at QoS 1 over TLS (`mqtts://MQTT_HOST:MQTT_PORT`), logged in as `MQTT_USERNAME` with client id `node-01`. Host, port and login come from `include/secrets.h`.
- The client is ESP-IDF's esp-mqtt, which runs in its own task; readings are queued with `esp_mqtt_client_enqueue`, so the 20 ms tamper loop never waits on the network. The client starts once Wi-Fi is up and reconnects on its own.
- One reading waits for its PUBACK at a time. The serial lines are `MQTT: connected`, `MQTT: lost`, `SENT: seq=<n> msg=<id>` and `PUBACK: msg=<id>`. A reading taken while the broker is down, or while the last one still waits for its PUBACK, is not sent: the node prints `WARNING: reading seq=<n> not sent: <why>` and the seq number is used up, so the server sees a gap. Keeping and replaying those readings is step 6.
- The broker's CA certificate: `scripts/ca_header.py` runs before every build and writes `include/broker_ca.h` (gitignored) from `../infra/certs/ca.crt`, the CA that `infra/make-certs.sh` made on this machine. Set `HEIMDALL_CA_FILE` to build with another CA file (the wrong-CA test). With no CA file the build still works, and the node prints `ERROR: no broker CA ...` and never connects: it never talks to a broker it has not checked.
- The broker's certificate must name `MQTT_HOST` as a DNS name. arduino-esp32 2.0.17 ships mbedtls 2.28, which ignores IP addresses in a certificate, so connecting by IP fails the name check unless the certificate also lists that IP as a DNS name. Run `infra/make-certs.sh` with the laptop's mDNS name (for example `my-laptop.local`) and set `MQTT_HOST` to it.
- The mDNS name is the computer's name plus `.local`, but Windows answers only to it in lower case with each `_` turned into `-`: a PC named `My_Laptop` is `my-laptop.local`. On the 2026-11-13 bench the hotspot was set to Private in Windows; Public was not tried with the right name. The node finds the name itself (lwIP sends a one-shot mDNS query), so no code is needed for it.
- Broker errors print once each in plain words: a refused login, a certificate not signed by our CA, or a certificate that does not name `MQTT_HOST`.
