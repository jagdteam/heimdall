# Architecture decision records

An architecture decision record (ADR) is a half-page note about one decision: the context, what was decided, the options rejected, and the consequences, with the date and who decided. It lets a later reader see why heimdall is built the way it is.

## Adding one

- Name the file `NNNN-short-title.md`, where `NNNN` is the next free four-digit number.
- Start from `0000-template.md`, the template, and fill in every section: Status, Date, Decided by, Context, Decision, Rejected options, Consequences.
- "Decided by" is the team by default; name a person only when that person explicitly made the call. A choice a person's own AI agent makes counts as that person's call.
- Add a line for it to the index below.

## Index

- 0001 [ESP32 node is the graded device](0001-esp32-node-is-the-graded-device.md): the course grades the node built on the class ESP32 kit; the Tello demo is ungraded and lives in `drone/`.
- 0002 [Wi-Fi and MQTT over LoRa and BLE](0002-wifi-mqtt-over-lora-and-ble.md): the node publishes over its own Wi-Fi to an MQTT broker with TLS; LoRa would need a gateway, BLE a relay.
- 0003 [TAK instead of Lattice](0003-tak-instead-of-lattice.md): the drone demo's map is a self-hosted FreeTAKServer, because the Lattice SDK application had no reply; decided by giuseppi.
- 0004 [Sign payloads with the ATECC608A](0004-sign-payloads-with-atecc608a.md): the chip signs every reading with ECDSA P-256 using a key that never leaves it; the server drops and counts unsigned or invalid messages.
- 0005 [Run the broker, InfluxDB, and Grafana in Docker](0005-broker-influxdb-grafana-in-docker.md): Mosquitto with per-login topic rules, InfluxDB, and Grafana run together on a team machine, not on hosted free tiers.
- 0006 [The server holds a tamper until an operator clears it](0006-server-holds-tamper-until-cleared.md): a node that said `tamper` stays `tamper` through a re-arm or a restart until `clear-tamper`; an arm counter in flash was not chosen now; decided by Andrew.
