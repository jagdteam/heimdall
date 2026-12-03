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
- 0007 [The node's faults never steer the drone](0007-node-faults-never-steer-drone.md): the drone side follows the server's node state; any state but `ok` shows the height as not corrected, and the node never makes the drone land, hover or move; decided by giuseppi.
- 0008 [Drone altitude and the ceiling alert in step 5, on recorded flights](0008-drone-altitude-on-recorded-flights-in-step-5.md): the graded server works them out from replayed Gjallarhorn flight logs, so the graded panel does not depend on the ungraded demo; decided by giuseppi.
- 0009 [The bench runs on a phone hotspot](0009-bench-on-a-phone-hotspot.md): a WPA2 hotspot the node and the broker machine both join, since the ESP32 cannot pass campus sign-in pages; decided by giuseppi.
- 0010 [The node reaches its broker by a DNS name in the certificate](0010-node-reaches-broker-by-dns-name.md): WPA2-Personal only, each broker machine with its own CA, and the broker named by `<pc-name>.local`, since the node's TLS library ignores IP names; decided by Johnny.
- 0011 [InfluxDB listens on the loopback only](0011-influxdb-on-loopback-only.md): port 8086 on 127.0.0.1, so the server on the same machine writes to it and nothing off the machine can reach it; decided by giuseppi.
- 0012 [A reading is confirmed only after it is stored](0012-confirm-readings-after-store.md): the server PUBACKs each reading after InfluxDB stores it, so the broker holds every unstored reading, even across a crash; decided by giuseppi.
- 0013 [Pressure and temperature stay required](0013-pressure-and-temperature-stay-required.md): the node skips a reading it cannot take, keeps its `seq` gap and says why; the server logs the gap; decided by giuseppi.
- 0014 [The ATECC608A is locked with its factory layout](0014-atecc608a-factory-layout-locked.md): both zones locked with Microchip's configuration unchanged, slot 0's own lock off until the end of the class, the public key in `keys/`; decided by Johnny.
