# ADR 0002: Wi-Fi and MQTT over LoRa and BLE

- Status: Accepted
- Date: 2026-11-04
- Decided by: the team

## Context

The node sends a signed JSON reading every 5 s to the server and must run 72 h on a 10,000 mAh power bank. The options were Wi-Fi, BLE, and the kit's SX1276/RFM95 LoRa module. The team agreed on the reasons below.

## Decision

The node uses the ESP32's built-in Wi-Fi and publishes over MQTT straight to the broker, with TLS on port 8883. The planned broker is HiveMQ Cloud's free tier, with Mosquitto in Docker for local development. Wi-Fi and MQTT were used in Activity 5. Publish and subscribe fits one node, one server, and later the drone laptop.

## Rejected options

- LoRa. The main reason: one node would need a second LoRa radio and an ESP32 at the server end as a gateway, for the team to build and secure; nothing is built with the module yet. At 125 kHz LoRa runs about 0.3 to 5.5 kbit/s, so a signed reading of about 200 bytes takes roughly 0.3 s of airtime at SF7 and 6 to 7 s at SF12, against a 5 s cycle. The module also shares the OLED's SPI bus.
- BLE. Used in Lab 4 with nRF Connect, but a BLE node cannot reach the server without a phone or laptop relaying, an extra hop that can fail and must be secured.

## Consequences

- Wi-Fi draws the most power of the three, so the power budget must show the 10,000 mAh bank lasts 72 h.
- The ESP32 can join WPA2-Enterprise networks, common on campus, only with extra firmware setup, and cannot complete web sign-in pages, so the 72 h run may need a network the team controls.
