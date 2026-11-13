# Power budget

How much current the node draws and how long the 10,000 mAh power bank lasts. Every number here is an estimate from the parts' datasheets until step 6 measures the real draw (HMDL-38); this file then gets the measured numbers next to these.

## Result

About 80 mA from the bank at 5 V, which gives about 79 h: only about 10% over the 72 h run. It holds only with the ESP32's Wi-Fi modem sleep on; with it off the bank lasts about 45 h. If the ESP32 and the board draw as much as the risks below allow, it drops to about 55 h, short of the run, so HMDL-38's measurement decides.

## How the node runs

- One reading every 5 s. The active work (read both sensors, sign, publish, receive the ack) takes about 100 ms of each cycle, 2%.
- Wi-Fi stays connected the whole time, in modem sleep between the access point's beacons. Modem sleep is Arduino-ESP32's default: core 2.x sets `WIFI_PS_MIN_MODEM` when the station starts, as `WiFi.setSleep(true)` does. The firmware must never switch it off. There is no Wi-Fi code yet (HMDL-27), so this is an assumption until then.
- No deep sleep: reconnecting Wi-Fi and TLS every 5 s would cost more than it saves, and the tamper check needs the MPU-6050 awake.
- The DevKit V1's 3.3 V regulator is linear, so the current drawn from the bank's 5 V is about the current the parts draw at 3.3 V, plus the regulator's own.

## Draw by part and state

| Part and state | Current | Source | Time share | Average |
|---|---|---|---|---|
| ESP32, Wi-Fi connected, modem sleep, CPU at 240 MHz | 30 to 68 mA; we use 50 mA | ESP32 Series Datasheet v5.3, Table 4-2 (modem-sleep) | about 96% | 48 mA |
| ESP32 radio receiving or sending (beacons, publish, ack) | 95 to 100 mA receive, up to 240 mA send | ESP32 Series Datasheet v5.3, Table 5-4; the send figures are at 50% duty cycle | about 4% | 5 mA |
| ATECC608A signing | at most 14 mA for about 50 ms per reading | ATECC608A summary datasheet DS40001977B, Table 2-5 (the maximum during ECC commands); the 50 ms is not in the public datasheet, so it is unverified | 1% | 0.14 mA |
| MPU-6050, accelerometer and gyroscope on, DMP off | 3.8 mA | MPU-6000/6050 Product Specification, section 6.3, p. 14 | 100% | 3.8 mA |
| BMP280, normal mode, temperature x2, pressure x16, 500 ms standby (`pressure_sensor.cpp`) | 720 µA while measuring pressure, 0.2 µA in standby | BMP280 datasheet, Table 2; averaged over our measuring cycle | 100% | 0.05 mA |
| SSD1306 OLED showing the readings | about 10 mA | estimate; grows with the number of lit pixels | 100% | 10 mA |
| Green LED while REF OK | about 5 mA | estimate | about 100% | 5 mA |
| Board: regulator, power LED, USB serial chip | about 8 mA | estimate; may be low (see Risks) | 100% | 8 mA |
| Buzzer, only on tamper | about 30 mA | estimate | 0% in a normal run | 0 mA |
| Total | | | | about 80 mA |

## Battery life

- The bank's 10,000 mAh is rated at its cells' 3.7 V: 37 Wh.
- At about 85% efficiency converting to 5 V, about 31.5 Wh reach the node: about 6,300 mAh at 5 V.
- 6,300 mAh / 80 mA = about 79 h.

What moves it:

| Change | Total draw | Bank lasts | Note |
|---|---|---|---|
| As above | about 80 mA | about 79 h | |
| Modem sleep off (ESP32 alone about 110 mA: its radio receives all the time at 95 to 100 mA, Table 5-4, plus the sends) | about 140 mA | about 45 h | fails the 72 h run |
| OLED off between updates | about 70 mA | about 90 h | closer to the bank's auto-off (see Risks) |
| MPU-6050 accelerometer only, gyroscope off (0.5 mA, the same specification) | about 77 mA | about 82 h | closer to the bank's auto-off; whether tamper needs the gyroscope is HMDL-26's call |
| ESP32 at the top of its modem-sleep range (68 mA) | about 97 mA | about 65 h | short of the run |
| ESP32 at 68 mA, and the board at about 25 mA | about 114 mA | about 55 h | short of the run |

## Risks

- Many power banks switch off when the draw stays under about 50 to 100 mA, and 80 mA is close to that line. Every saving in the table above moves the draw toward it. Not yet measured on our bank.
- The ESP32's modem-sleep current, the biggest line, depends on how busy the CPU is. The firmware loop polls the button and the MPU-6050 all the time; HMDL-26 (#16) adds a 5 ms rest to each loop to help. Near 68 mA, the total is about 97 mA and the bank lasts about 65 h.
- The board line may be low. The CP2102 USB serial chip draws about 20 mA in normal operation and about 0.1 mA suspended (CP2102 datasheet), and nobody knows yet which it does on a power bank, which is not a USB host. The AMS1117 regulator draws about 5 mA itself. Together that puts the board near 25 mA; with the ESP32 near 68 mA as well, the total is about 114 mA and the bank lasts about 55 h.
- So the margin over 72 h is small, and the downside is a run that ends early. HMDL-38's measurement is the deciding check.

HMDL-38 checks all of these before the 72 h run starts, with a USB current meter: the average over 10 minutes, the peak while publishing, and the bank left on the node for at least an hour, at the lowest draw we would actually run, not only the average, to confirm it stays on.
