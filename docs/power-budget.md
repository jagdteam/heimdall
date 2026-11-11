# Power budget

How much current the node draws and how long the 10,000 mAh power bank lasts. Every number here is an estimate from the parts' datasheets until step 6 measures the real draw (HMDL-38); this file then gets the measured numbers next to these.

## Result

About 80 mA from the bank at 5 V, which gives about 79 h: only about 10% over the 72 h run. It holds only with the ESP32's Wi-Fi modem sleep on; with it off the bank lasts about 45 h.

## How the node runs

- One reading every 5 s. The active work (read both sensors, sign, publish, receive the ack) takes about 100 ms of each cycle, 2%.
- Wi-Fi stays connected the whole time, in modem sleep between the access point's beacons. Modem sleep is Arduino-ESP32's default (`WiFi.setSleep(true)`); the firmware must never switch it off.
- No deep sleep: reconnecting Wi-Fi and TLS every 5 s would cost more than it saves, and the tamper check needs the MPU-6050 awake.
- The DevKit V1's 3.3 V regulator is linear, so the current drawn from the bank's 5 V is about the current the parts draw at 3.3 V.

## Draw by part and state

| Part and state | Current | Source | Time share | Average |
|---|---|---|---|---|
| ESP32, Wi-Fi connected, modem sleep, CPU at 240 MHz | 30 to 68 mA; we use 50 mA | ESP32 datasheet, modem-sleep range | about 96% | 48 mA |
| ESP32 radio receiving or sending (beacons, publish, ack) | 95 to 100 mA receive, up to 240 mA send | ESP32 datasheet, RF power table | about 4% | 5 mA |
| ATECC608A signing | about 14 mA for about 50 ms per reading | ATECC608A datasheet, active current | 1% | 0.1 mA |
| MPU-6050, accelerometer and gyroscope on | 3.9 mA | MPU-6050 product specification | 100% | 3.9 mA |
| BMP280, normal mode, 500 ms standby | under 0.1 mA | BMP280 datasheet | 100% | 0.1 mA |
| SSD1306 OLED showing the readings | about 10 mA | estimate; grows with the number of lit pixels | 100% | 10 mA |
| Green LED while REF OK | about 5 mA | estimate | about 100% | 5 mA |
| Board: regulator, power LED, USB serial chip | about 8 mA | estimate | 100% | 8 mA |
| Buzzer, only on tamper | about 30 mA | estimate | 0% in a normal run | 0 mA |
| Total | | | | about 80 mA |

## Battery life

- The bank's 10,000 mAh is rated at its cells' 3.7 V: 37 Wh.
- At about 85% efficiency converting to 5 V, about 31.5 Wh reach the node: about 6,300 mAh at 5 V.
- 6,300 mAh / 80 mA = about 79 h.

What moves it:

| Change | Total draw | Bank lasts |
|---|---|---|
| As above | about 80 mA | about 79 h |
| Modem sleep off (ESP32 alone about 110 mA) | about 140 mA | about 45 h |
| OLED off between updates | about 70 mA | about 90 h |

## Risks

- Many power banks switch off when the draw stays under about 50 to 100 mA, and 80 mA is close to that line. Not yet measured on our bank.
- The margin over 72 h is small, so a wrong estimate of the ESP32's modem-sleep current, the biggest line, decides the run.

Both are checked by HMDL-38 before the 72 h run starts: the average over 10 minutes and the peak while publishing, with a USB current meter, and the bank left on the node for at least an hour to confirm it stays on.
