# Bill of materials

Every part Heimdall uses, with how many and where it came from. A blank cell means the value is not written down anywhere we can point to; fill it in from a receipt or the kit sheet, do not guess. Pins and quirks for the kit parts are in the team brain's `architecture/kit-pinout.md` and in `node/include/pins.h`.

## The node (graded)

All of these come from the class kit, which the course lends to each team and takes back at the end.

| Part | Model | Qty | Used for | Source | Unit price |
|---|---|---|---|---|---|
| Microcontroller board | ESP32 DevKit V1 (WROOM-32) | 1 | Runs the firmware, Wi-Fi, MQTT over TLS | Class kit | |
| Pressure and temperature sensor | BMP280 (I2C 0x76) | 1 | The reference pressure and temperature, every 5 s | Class kit | |
| Accelerometer and gyroscope | MPU-6050 (I2C 0x68) | 1 | Tilt and tamper detection | Class kit | |
| Secure element | ATECC608A, Qwiic (I2C 0x60) | 1 | Holds the signing key; signs every reading | Class kit | |
| Display | SSD1306 128x64 OLED, SPI | 1 | Readings, status row, REF line | Class kit | |
| LED, green | | 1 | REF OK (D15) | Class kit | |
| LED, orange | | 1 | Tamper (D2) | Class kit | |
| LED, blue | | 1 | Spare, wired to D4 | Class kit | |
| Resistor, 220 ohm | | 3 | One in series with each LED | Class kit | |
| Push button | | 1 | Arm, re-arm, disarm (D32) | Class kit | |
| Passive buzzer | | 1 | Tamper alarm (D27) | Class kit | |
| Breadboard | | | Holds the parts | Class kit | |
| Wiring: jumper wires, and a Qwiic cable if the ATECC608A is wired by its Qwiic port | | | I2C and SPI wiring | Class kit | |

In the kit, not used by the node: a second button, a potentiometer, a servo, and a LoRa SX1276/RFM95 module. They are not part of the build.

The parts above were checked against the kit pinout note. Its kit sheet names the orange LED "red" and the blue LED "yellow"; the parts on the board are orange and blue.

## Power

| Part | Model | Qty | Used for | Source | Unit price |
|---|---|---|---|---|---|
| USB power for the node | The server machine's USB port (Gusion) | 1 | Powered the node for the 72 h run, for steady power as the course asks | Team member's laptop | |
| USB power bank, 10,000 mAh | | 1 | The planned battery supply (`docs/power-budget.md`); not used for the 72 h run, so its low-draw cut-off was never tested | | |
| USB cable | | 1 | Board to power, and flashing | | |

The node draws about 80 mA at 5 V by prediction (`docs/power-budget.md`); a rough phone-based reading gave about 70 mA. There was no USB current meter.

## The server machine

One team machine runs the broker, InfluxDB, Grafana and the server, and stays on through a long run. For the 72 h run it was Gusion, Johnny's Windows laptop.

| Part | Model | Qty | Used for | Source | Unit price |
|---|---|---|---|---|---|
| Laptop | Gusion, Windows | 1 | Broker, server, InfluxDB and Grafana | Team member's own | |
| Wi-Fi network | 2.4 GHz, WPA2-Personal access point; the run used ResNet; bench tests used a phone hotspot | 1 | The node's link to the broker | | |

Software on it, all free to use:

| Software | Version | Source |
|---|---|---|
| Docker (Docker Desktop on Windows and Mac) | | docker.com |
| Mosquitto | 2.1.2 (`eclipse-mosquitto:2.1.2-alpine`, in the compose file) | Docker image |
| InfluxDB | 2.9.1 (`influxdb:2.9.1-alpine`) | Docker image |
| Grafana | 13.2.6 (`grafana/grafana:13.2.6`) | Docker image |
| Python | 3.11 or newer for `server/`; 3.12 or newer for `drone/` | python.org |
| PlatformIO | Core 6.2.0 in CI; `espressif32@6.9.0` platform | platformio.org |
| Node.js | 22, for `gjallarhorn/` | nodejs.org |
| git and bash | | git-scm.com |

Each image is pinned by version and by digest in `infra/docker-compose.yml`. The exact Python packages are pinned in `server/constraints.txt`.

## The drone demo (ungraded)

Not part of the graded device. It lives in `drone/` and `gjallarhorn/`.

| Part | Model | Qty | Used for | Source | Unit price |
|---|---|---|---|---|---|
| Drone | Ryze Tello | 1 | Flown indoors for the demo; the only thing Gjallarhorn talks to | | |
| Laptop for Gjallarhorn and vision | A Mac with a GPU for the people count (YOLOv8s); giuseppi's is a MacBook Pro M4 | 1 | Runs Gjallarhorn and `drone/` | giuseppi's own | |
| Controller | Xbox controller, or the keyboard | 1 | Flies the Tello through Gjallarhorn | | |
| Second network link | A USB Wi-Fi adapter or a phone's USB tethering (the 2026-12-01 checkoff used an Android phone) | 1 | The laptop sits on the Tello's Wi-Fi and still reaches the broker | | |
| Phone running iTAK or ATAK-CIV | | 1 | Shows the TAK map | | |
| FreeTAKServer | | 1 | Self-hosted TAK map server (step 7) | Software | |

Anyone flying must hold a free FAA TRUST certificate (`gjallarhorn/README.md`, Safety).

## Prices

No price is recorded in the repo or the team brain for any part above. A travel router (about $30) was once considered for the 72 h run's network (decision 0013 in the team brain); it was not listed as bought, so it is not above.
