# node

Firmware for the graded device: an ESP32 DevKit V1 from the class kit with a BMP280 (pressure, temperature), an MPU-6050 (tilt), an ATECC608A (signing), an SSD1306 OLED, three LEDs, a buzzer, and a button. Built with PlatformIO on the Arduino framework.

Here now: `include/secrets.example.h`, the template for the node's Wi-Fi and MQTT credentials. Copy it to `include/secrets.h`, which git ignores, and put the real values there.

Filled in by step:

- Step 2: `platformio.ini`; BMP280 and then MPU-6050 readings printed over serial; the arm button and a tamper flag that stays set until re-armed, saved in flash; one header that holds every pin, with one comment per pin.
- Step 3: NTP time and a boot counter in flash; readings published in the format of `docs/data-schema.md` to the MQTT broker over TLS, unsigned until step 4; the broker's CA certificate, which is public, in a normal header.
- Step 4: every reading signed by the ATECC608A (ECDSA P-256), with a private key made inside the chip that never leaves it.
- Step 5: the OLED and LEDs show the server's ack, and the tamper alarm sounds the buzzer and lights an LED (part of the vertical slice).
- Step 6: flash buffer during outages, reconnect, watchdog.

Build and flash instructions: added in step 2.
