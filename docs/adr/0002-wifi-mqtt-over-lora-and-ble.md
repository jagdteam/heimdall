# ADR 0002: Wi-Fi and MQTT over LoRa and BLE

- Status: Accepted
- Date: 2026-11-04
- Decided by: the team

## Context

The node sends a signed JSON reading every 5 s to the server and must run 72 h on a 10,000 mAh power bank. Three radios were on the table: Wi-Fi, BLE, and the kit's SX1276/RFM95 LoRa module. The team agreed on the reasons below on 2026-11-04.

## Decision

The node uses the ESP32's built-in Wi-Fi and publishes over MQTT straight to the broker, with TLS on port 8883. The planned broker is the HiveMQ Cloud free tier, with Mosquitto in Docker for local development. Wi-Fi and MQTT were used in Activity 5. Publish and subscribe fits one node, one server, and later the drone laptop.

## Rejected options

- LoRa. The module is in the kit, but nothing is built with it yet. One node would need a second LoRa radio plus an ESP32 at the server end as a gateway, which the team would have to build and secure. LoRa's low data rate means a signed reading every 5 s uses a large share of airtime. The module also shares the SPI bus with the OLED.
- BLE. It was used in Lab 4 with nRF Connect on a phone, but a BLE node cannot reach the server without a phone or laptop relaying. That relay is an extra hop that can fail and must be secured.

## Consequences

- Wi-Fi draws the most power of the three radios, so the power budget must show the 10,000 mAh bank lasts 72 h.
- Campus Wi-Fi often uses enterprise logins or sign-in pages, which the ESP32 handles poorly, so the 72 h run may need a network the team controls.
