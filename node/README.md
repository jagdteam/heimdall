# node

Firmware for the graded device: an ESP32 DevKit V1 from the class kit with a BMP280 (pressure, temperature), an MPU-6050 (tilt), an ATECC608A (signing), an SSD1306 OLED, three LEDs, a buzzer, and a button. Built with PlatformIO on the Arduino framework.

Here now:

- `platformio.ini`: two environments. `esp32` builds and flashes the firmware; `native` runs the host-side unit tests on your computer.
- `include/pins.h`: every pin the node uses, one comment per pin, taken from the team brain's kit pinout.
- `src/`: `main.cpp` prints one reading every 5 s; `PressureSensor` wraps the BMP280 (0x76) and `TiltSensor` wraps the MPU-6050 (0x68), both on I2C D21/D22.
- `lib/tilt_math/`: the tilt angle math, free of Arduino code so it is tested on the host; `test/test_tilt_math/` holds its tests.
- `lib/banner_art/`: the HEIMDALL banner art (block letters, colors, pixel glyphs), free of Arduino code and tested on the host; `SerialBanner` animates it on serial and `OledDisplay` on the OLED at boot.
- `lib/reading_range/`: marks a pressure or temperature outside the BMP280's measuring range as unknown (NAN), free of Arduino code and tested on the host.
- `lib/reading_format/`: turns a reading into text for the OLED (`--` when unknown), free of Arduino code and tested on the host; `OledDisplay` shows the live readings with it.
- `include/secrets.example.h`: the template for the node's Wi-Fi and MQTT credentials. Copy it to `include/secrets.h`, which git ignores, and put the real values there.

Filled in by step:

- Step 2: `platformio.ini`; BMP280 and then MPU-6050 readings printed over serial; the arm button and a tamper flag that stays set until re-armed, saved in flash; one header that holds every pin, with one comment per pin.
- Step 3: NTP time and a boot counter in flash; readings published in the format of `docs/data-schema.md` to the MQTT broker over TLS, unsigned until step 4; the broker's CA certificate, which is public, in a normal header.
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

At boot a colored HEIMDALL banner prints first and the OLED shows a splash, then pressure (hPa), temperature (C) and tilt (deg), updated every 5 s. The OLED is on SPI, which gives no reply, so the node cannot tell whether a screen is plugged in: without one it keeps running and the screen simply stays blank. After that, one line every 5 s:

```
heimdall node: sensors ready
p_hpa=1011.534 temp_c=26.25 tilt_deg=4.5
```

Indoors the pressure reads about 1000 to 1025 hPa. The temperature reads a few degrees warm because the board heats the sensor. The tilt reads near 0 when the board lies flat and rises toward 90 as it is tipped onto its edge. If a sensor does not answer at boot, the node prints `ERROR:` with the sensor's name every 5 s instead. If the BMP280 gives a pressure or temperature outside what it can measure (300 to 1100 hPa, -40 to 85 C), for example after it drops off the bus, the node prints a `WARNING:` line, the serial value reads `nan`, and the OLED shows `--`.
