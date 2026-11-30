# Data schema v1

This is the format of every message between the node, the server, and the drone laptop, so each side can be built and tested against the same rules. Status: v1, in use by the node and the server. Owner: giuseppi.

## Messages at a glance

| Message | Topic | From, to | QoS, retain | Signed by |
|---|---|---|---|---|
| Reading | `heimdall/v1/node/<node>/reading` | node to server, and any other verifier | 1, no | the node's ATECC608A |
| Ack | `heimdall/v1/node/<node>/ack` | server to node | 0, no | the server's key |
| Drone state | `heimdall/v1/drone/<drone>/state` | drone laptop to server | 0, no | the laptop's key |
| Node state | `heimdall/v1/node/<node>/state` | server to drone laptop | 0, no | the server's key |
| Drone altitude | `heimdall/v1/drone/<drone>/altitude` | server to drone laptop | 0, no | the server's key |

- Transport: MQTT over TLS on port 8883 ([ADR 0002](adr/0002-wifi-mqtt-over-lora-and-ble.md)). The node uses MQTT 3.1.1. The server uses MQTT 5 for two features: a session that never expires, so the broker keeps readings for it while it is down, and Receive Maximum, so the broker sends it at most 20 readings it has not yet confirmed. No message format depends on MQTT 5.
- The server sends the drone laptop the node's state, and the corrected height with the ceiling alert, for the TAK map and GJ (see Server to drone laptop). Grafana raises the same ceiling alert from the stored `ceiling_alert` field (see Drone altitude).
- Every message is signed the same way (see Signing), and the server drops and counts every message that fails a check.
- The node subscribes only to its own ack topic and acts on nothing else it receives. Arming and re-arming stay on the physical button.
- There is no status or last-will topic. An unsigned "offline" message proves nothing, and the server's node state shows a silent node as `stale` within 15 s.

## Conventions

- Ids: `<node>` and `<drone>` match `[a-z0-9-]{1,32}`. The first node is `node-01`; the Tello is `tello-01`.
- Time: `ts` is UTC milliseconds since the Unix epoch in every message, like GJ's logs.
- Units go in field names: `_hpa`, `_c`, `_deg`, `_m`, `_cm`, `_pct`, `_s`, `_ms`.
- Bodies are one JSON object, UTF-8, ASCII only, no spaces. Receivers ignore unknown fields and never depend on key order.
- Versioning: `v` in every body and `v1` in every topic. Adding an optional field keeps v1. Removing, renaming, or changing the meaning of a field moves to `v2` topics, which the server can run next to v1 during a switch.

## Reading (node to server)

One reading every 5 s.

| Field | Type | Meaning |
|---|---|---|
| `v` | int | Schema version, `1`. |
| `node` | string | Node id; must equal `<node>` in the topic. |
| `boot` | int | Boot counter in the ESP32's NVS flash, raised by 1 before the first reading of each boot. |
| `seq` | int | Reading number in this boot: 0 first, then +1 per reading. A missing number is a missed reading. |
| `ts` | int | When the reading was taken, UTC ms. |
| `up_ms` | int | Milliseconds since this boot. |
| `p_hpa` | number | BMP280 pressure, hPa, 3 decimals (0.1 Pa). |
| `temp_c` | number | BMP280 temperature, °C, 2 decimals. |
| `tilt_deg` | number or null | Angle between gravity now and at arming, degrees, 1 decimal; `null` while not armed. |
| `armed` | bool | Tamper detection is armed. |
| `tamper` | bool | Moved or bumped since arming. Stays `true` in every reading until re-armed with the button. The server holds it past a re-arm until an operator clears it (Node state). |

There is no battery field; `up_ms` and `boot` show uptime and reboots instead (see Considered and not chosen).

Example body, 155 bytes:

```
{"v":1,"node":"node-01","boot":3,"seq":51204,"ts":1794212345678,"up_ms":9015000,"p_hpa":1009.842,"temp_c":21.63,"tilt_deg":0.2,"armed":true,"tamper":false}
```

Rules for the node:

- No reading is taken before NTP has set the clock after power-on, so `ts` is always real. The time from power-on to the first NTP answer shows as a gap. Step 6 checks whether the clock survives a watchdog reset; if it does, those reboots leave no gap.
- During a Wi-Fi or broker outage, signed messages go to the flash buffer exactly as signed and are replayed byte for byte, oldest first, with live readings queued behind them.
- One reading in flight at a time: publish the next only after the broker's PUBACK, then delete the acknowledged one from the buffer. This keeps `(boot, seq)` in order at the server. It needs an MQTT library that publishes at QoS 1 and reports the PUBACK. PubSubClient publishes only at QoS 0, so use esp-mqtt, ESP-IDF's client, which the Arduino framework can call.
- `armed`, the gravity reference taken at arming, and `tamper` are saved in NVS, so they survive any reboot. At boot an armed node takes a fresh gravity reading; if it differs from the saved reference by more than the tamper threshold, `tamper` becomes true. Only the button clears `tamper` on the node; the server's hold on it ends only when an operator clears it (Node state).

## Signing

Every message is a JWS in compact form (RFC 7515) with ES256 (RFC 7518): ECDSA P-256 with SHA-256, the scheme [ADR 0004](adr/0004-sign-payloads-with-atecc608a.md) picked. It is three base64url parts, without `=` padding, joined by dots: `header.body.signature`.

- `header` is always `eyJhbGciOiJFUzI1NiJ9`, the base64url of `{"alg":"ES256"}`. Receivers compare it as a fixed string and never parse it, so no message can choose its own algorithm.
- `body` is the base64url of the exact body bytes. The signature covers those bytes, so the JSON is never re-encoded before checking: receivers verify first, then decode and parse.
- `signature` is the base64url of 64 bytes: r then s, 32 bytes each, big-endian. That is both the ES256 format and what the ATECC608A returns.

Node side: build the body; take the signing input `header + "." + base64url(body)`; hash it with SHA-256 (mbedtls or the chip); sign the 32-byte digest with CryptoAuthLib's `atcab_sign`; append `"." + base64url(r || s)`. mbedtls gives plain base64: swap `+` for `-` and `/` for `_`, and drop `=`. A 155-byte body makes a 315-byte message, which fits esp-mqtt's default 1024-byte buffer.

Server side: split into exactly three parts; check the header string; decode the signature and require 64 bytes; verify with PyJWT (`jwt.api_jws.PyJWS().decode(message, public_key_pem, algorithms=["ES256"])`) or with `cryptography`, which wants DER, so convert with `encode_dss_signature(r, s)`. The drone laptop can verify the same messages with the `jose` package in TypeScript.

An ECDSA signature is not unique: `(r, s)` and `(r, n - s)` both verify. Never use a signature as a message id; use `(node, boot, seq)`.

## Server checks

For each message on `heimdall/v1/node/+/reading`, in this order. The first failure drops the message and writes one `node_reject` point with that reason.

1. `unknown_id`: no public key for `<node>`.
2. `malformed`: not three base64url parts, a different header, or a signature that is not 64 bytes.
3. `bad_signature`: the ES256 check fails against the node's public key.
4. `bad_body`: not JSON, `v` is not 1, a required field is missing or has the wrong type, or `node` differs from the topic id.
5. `duplicate`: `(boot, seq)` equals the last accepted. Normal after a QoS 1 resend.
6. `replay`: `(boot, seq)` is lower than the last accepted, comparing `boot` first, then `seq`; or `ts` is earlier than the node's latest `node_reset`.
7. `bad_time`: `ts` is more than 60 s ahead of the server clock, or more than 7 days old.

Then the server writes the reading, stores `(boot, seq)` as the last accepted, and sends an ack. At start the server reads the last accepted `(boot, seq)` back from the node's `node_reading` points newer than its latest `node_reset`, so a restart does not reopen replays. It reads back that reading whole, the time of the node's newest `node_reject` other than `duplicate` since that reset, and its held tamper, so the node's state (Node state) goes on as before the restart.

A deliberate flash erase resets `boot`. Before the node comes back, an operator writes a `node_reset` point for it with a server command (runbook). The server then counts only readings newer than the reset, and rule 6 drops any reading taken before it, so no reading from before the erase can be replayed. The history stays in InfluxDB.

The server subscribes at QoS 1 with a persistent session (clean session off), so the broker holds readings while the server is down.

## Ack (server to node)

One ack per accepted reading, signed like a reading but with the server's own P-256 key. The node has the server's public key built into its firmware.

| Field | Type | Meaning |
|---|---|---|
| `v` | int | Schema version, `1`. |
| `node`, `boot`, `seq` | | Copied from the accepted reading. |
| `state` | string | The node's state (see Node state), worked out right after this reading was accepted. |

```
{"v":1,"node":"node-01","boot":3,"seq":51204,"state":"ok"}
```

The node shows REF OK (green LED and OLED) only while it holds a valid ack for its own `node` and current `boot`, with `state` equal to `ok` and a `seq` at most 2 behind its current `seq` (its own reading and the next two, so REF OK goes off within 15 s of the last ok ack). That way the green LED means the same as the server's `ok`, including when the server is `rejecting`. The ack is signed because otherwise anyone who can publish to the broker could turn the green LED on without the server checking anything.

## Drone state (drone laptop to server)

Part of the drone code (README step 7), and in use by the server, which checks it live when `DRONE_PUBLIC_KEY_PATH` is set (server/README.md). The laptop republishes each Tello state packet, about 10 a second, signed with the laptop's key.

| Field | Type | Meaning |
|---|---|---|
| `v` | int | Schema version, `1`. |
| `drone` | string | Drone id; must equal `<drone>` in the topic. |
| `ts` | int | When the laptop received the packet, UTC ms. |
| `baro_m` | number | Tello `baro`, m. |
| `h_cm` | int | Tello `h`: cm above takeoff, barometric. |
| `tof_cm` | int | Tello `tof`: cm to the floor; 10 means on the floor. |
| `bat_pct` | int | Tello `bat`, %. |
| `motor_s` | int | Tello `time`: seconds the motors have run. Frozen for 2.5 s or more means the motors are off. |

```
{"v":1,"drone":"tello-01","ts":1794212345702,"baro_m":-23.41,"h_cm":72,"tof_cm":81,"bat_pct":87,"motor_s":42}
```

Every `int` field (`ts`, `h_cm`, `tof_cm`, `bat_pct`, `motor_s`) must be a JSON integer, written with no decimal point or exponent: `72`, not `72.0` or `7.2e1`. The server drops anything else as `bad_body`, even where a JSON Schema `integer` would accept it. `ts` must be strictly increasing: each state's `ts` newer than the last one the laptop sent. Two packets stamped in the same millisecond, or a laptop clock that steps back, would drop the later ones as `replay`, so stamp each as `max(now, last ts + 1)`.

The server runs the same checks with two changes: drone state is live only, so `bad_time` means more than 5 s away from the server clock in either direction, and `replay` means a `ts` not newer than the last accepted one. There are no buffered drone messages and no duplicates. A laptop clock more than 5 s off drops every state as `bad_time`; the server logs it at most once every 10 s, with how many seconds the clock is off, and stores nothing for it, since `node_reject` is for nodes.

A signed drone state, with its throwaway public key, is in `server/tests/fixtures/drone-state-v1/` for the laptop's publisher to test against, with the same state written with `h_cm` as `72.0`, which the server drops as `bad_body`.

## Server to drone laptop

Two messages, each signed like the ack with the server's key, which the laptop checks against `keys/server.pub`. Anyone with a broker login could otherwise send the laptop a false height or an `ok` that hides a tamper. The laptop shows what they say and never works out a node state, a correction, or an alert of its own (decision 0008 in the team brain).

### Node state (server to drone laptop)

The server publishes each node's state every 5 s, each time it works it out (see Node state). A node that turns `rejecting` or `tamper` reaches the laptop in the first node state after the server notices, one 5 s tick later at most, unless that message is lost; a lost one is replaced 5 s later.

| Field | Type | Meaning |
|---|---|---|
| `v` | int | Schema version, `1`. |
| `node` | string | Node id; must equal `<node>` in the topic. |
| `ts` | int | When the server worked the state out, UTC ms, by the server's clock. |
| `state` | string | `rejecting`, `tamper`, `stale`, `unarmed`, or `ok`. |
| `age_s` | number or null | Age of the node's newest accepted reading at `ts`, s, to the millisecond, not rounded; `null` when the node has no accepted reading since its latest reset. |

```
{"v":1,"node":"node-01","ts":1794212350000,"state":"tamper","age_s":2.3}
```

### Drone altitude (server to drone laptop)

One per accepted drone state while the drone is flying, about 10 a second, holding the same values as the `drone_altitude` point (see Drone altitude). The ceiling alert travels in it, so the laptop never holds an alert without the height it was judged on.

| Field | Type | Meaning |
|---|---|---|
| `v` | int | Schema version, `1`. |
| `drone` | string | Drone id; must equal `<drone>` in the topic. |
| `ts` | int | Copied from the drone state this altitude is for, UTC ms, by the laptop's clock. |
| `alt_m` | number | Height above the takeoff point, m, 3 decimals. |
| `corrected` | bool | The node corrected `alt_m`; `false` means it is the drone's own `h_cm / 100`. |
| `ceiling_margin_m` | number | Room left below the ceiling, m, 3 decimals. |
| `ceiling_alert` | bool | The unrounded `ceiling_margin_m` is below the server's alert margin, so a margin shown as `0.500` can come with `true`. |

```
{"v":1,"drone":"tello-01","ts":1794212345702,"alt_m":0.665,"corrected":true,"ceiling_margin_m":2.335,"ceiling_alert":false}
```

### What the laptop does with them

The laptop checks each message in the order the server checks drone state, from `malformed` on: the JWS form, the signature against `keys/server.pub`, the body, then `replay` for a `ts` not newer than the last one it accepted for that node or drone, and `bad_time` for a `ts` more than 5 s from its clock either way. It drops and counts any message that fails.

- The body check drops any body missing a field its table lists, as the node does for the ack. The ack and node state are both signed with the server's key and carry no type field, so this is what keeps one from passing as the other: an ack has no `ts` or `age_s`, and a node state has no `boot` or `seq`.
- Only node state carries the server's clock. An altitude's `ts` is the laptop's own, copied from its drone state, so the 5 s check on node state is what catches a laptop clock that is off from the server's. A laptop clock more than 5 s off also makes the server drop its drone states, so no altitude comes back.
- With no valid node state for more than 15 s (3 missed), the laptop shows the server as lost, and shows the Tello's own `h` only marked as not corrected.
- The laptop knows from its own `motor_s` whether the motors are running (see Drone state). While they are and no valid altitude has arrived for about 1 s, it shows "no server altitude", never "landed", since the server may be dropping its drone states. While they are frozen, no altitude is expected.

### Broker access

`infra/mosquitto/acl` lets only `server` publish both topics (`topic write heimdall/v1/node/+/state` and `topic write heimdall/v1/drone/+/altitude`), and lets `tello-01` read every node's state and its own altitude (`topic read heimdall/v1/node/+/state` and `topic read heimdall/v1/drone/tello-01/altitude`). The delivery and refusal tests are in `infra/tests/broker-tests-laptop.sh`, run by `infra/tests/test-broker.sh`.

## Node state (server)

Every 5 s the server sets each node's state. The first match wins:

1. `rejecting`: a message on this node's topic was dropped in the last 60 s for any reason except `duplicate`.
2. `tamper`: the newest accepted reading has `tamper: true`, or a tamper is held (below).
3. `stale`: the newest accepted reading's `ts` is more than 15 s old (3 missed readings).
4. `unarmed`: the newest accepted reading has `armed: false`.
5. `ok`: none of the above. This is REF OK.

A re-arm or a disarm sets the node's `tamper` back to `false`, so the server holds a tamper itself (ADR 0006). From the first accepted reading with `tamper: true`, the node stays `tamper` until an operator clears it with a server command (runbook), which writes a `node_tamper_clear` point. A re-arm, a disarm, a server restart, or a `node_reset` does not end the hold. At start and at every 5 s state tick the server reads back the node's newest `node_tamper_clear`, so a clear takes effect within 5 s without a restart; any `node_reading` with `tamper: true` stamped at or after it (all of them when there is none) means the node is held, from that reading's `ts`. A reading taken before the clear, such as one the node buffered while offline and sends later, does not start a new hold. While held, the ack and `node_state` say `tamper`, `age_s` is still the age of the newest accepted reading, and `rejecting` still comes first.

## Drone altitude (server)

At takeoff, when `motor_s` starts counting after being frozen, the server stores the drone's `baro_m` as `b0` and the node's newest `p_hpa` as `p0`. For each drone state after that:

```
alt_m = (baro_m - b0) - (H(p) - H(p0))
H(p)  = 44330.8 * (1 - (p / 1013.25) ** 0.190263)    # metres
```

`p` is the node's newest accepted pressure. `H(p) - H(p0)` is how far the room's pressure has moved since takeoff, as a height. Near sea level 1 hPa is about 8.3 m, so a slow 1 hPa weather change would move an uncorrected drone height by about 8 m. The node is used only while its state is `ok`; otherwise the server falls back to `h_cm / 100` and marks the value as not corrected. If the node is not `ok` at takeoff, `p0` is its pressure the first time it is `ok` in that flight, so the room's pressure change before then is not corrected. The server's first state from a drone on the floor (`tof_cm` 10) counts as motors off for 2.5 s already, so a takeoff just after the feed starts is not missed. `ceiling_margin_m = ceiling - alt_m` is the room left above the drone, so `alt_m + ceiling_margin_m` is the ceiling. `ceiling_alert` is true while `ceiling_margin_m` is below the alert margin, 0.5 m. The ceiling height and the alert margin are server settings, not message fields. Only the server compares against the margin, so Grafana and the drone laptop act on `ceiling_alert` and keep no copy of the number.

## InfluxDB

The bucket keeps at least 30 days. Tags hold only ids and reasons, so the number of series stays small.

| Measurement | Tags | Fields | Time |
|---|---|---|---|
| `node_reading` | `node` | `p_hpa`, `temp_c`, `tilt_deg` (left out when null), `armed`, `tamper`, `boot`, `seq`, `up_ms`, `jws` | `ts`, plus `seq` in ns |
| `node_reject` | `node` (`unknown` when the id has no key), `reason` | `count` = 1 | when received |
| `node_state` | `node` | `state`, `age_s` (age of the newest accepted reading) | every 5 s |
| `node_reset` | `node` | `reason` | when the operator reset it |
| `node_tamper_clear` | `node` | `reason`, `by` (the operator's login on the machine that ran the command) | when the operator cleared its held tamper |
| `drone_state` | `drone` | `baro_m`, `h_cm`, `tof_cm`, `bat_pct`, `motor_s` | `ts` |
| `drone_altitude` | `drone` | `alt_m`, `corrected`, `ceiling_margin_m`, `ceiling_alert` | `ts` |

A `node_reading` is stored at its `ts` in milliseconds plus `seq % 1000000` in the nanoseconds below it. InfluxDB keeps one point per measurement, tags, and time, so two readings with the same `ts`, as after the node's clock steps back, would otherwise leave only the second and lose the first one's `jws`. Anything read at millisecond precision still sees `ts`. Refusing a `ts` that does not move forward was not chosen: after a clock step back it would drop good readings for as long as the clock is behind.

`jws` is the whole signed message, so any stored reading can be checked again later against the node's public key. At 315 bytes every 5 s that is about 5.4 MB a day.

## Keys

| Key | Where it lives |
|---|---|
| Node private key | Inside the ATECC608A; it never leaves the chip. |
| Node public key | `keys/node-01.pub`, committed. |
| Server private key | Only on the server, in a gitignored file whose path is in `.env`. |
| Server public key | `keys/server.pub`, committed, built into the node firmware, and read by the drone laptop. |
| Laptop private key | Only on the drone laptop, in a gitignored file. |
| Laptop public key | `keys/tello-01.pub`, committed. The server reads it from `DRONE_PUBLIC_KEY_PATH` in `.env`; empty means no live drone state. |

Public keys are PEM files (SubjectPublicKeyInfo) named `*.pub`. The secret check passes them as it is today and still blocks any private key block (tested on 2026-11-09), so no rule changes; `*.pem` stays forbidden. The chip's GenKey returns 64 raw bytes, X then Y. The public key's DER is the fixed prefix `3059301306072a8648ce3d020106082a8648ce3d03010703420004` followed by those 64 bytes, then base64 between the PEM header and footer lines. Step 4 changes `NODE_PUBLIC_KEY_PATH` in `.env.example` to `keys/node-01.pub`.

The schema needs one P-256 private key slot in the ATECC608A that signs an outside 32-byte digest. The rest of the slot layout and the permanent lock are step 4's job ([ADR 0004](adr/0004-sign-payloads-with-atecc608a.md)).

## Test vector

Made with throwaway keys for this document only; they are not any real node's or server's keys. A verifier that accepts these two messages and rejects them after any one-character change is working. Each message is printed as its three parts, header, body, and signature, one per line, because secret scanners such as gitleaks read a whole compact message as a login token. Join the three lines with `.` to get the message.

Node public key:

```
-----BEGIN PUBLIC KEY-----
MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEUF1nSPTPo8gJPYGApB2HZVXflvAj
I6jOSZ4/dxJKZzHkMuC7gYxglaL/Sxpr/sk6t+NBZv1K0onaj27g4Uh8iw==
-----END PUBLIC KEY-----
```

The same key as the chip's raw X then Y:

```
505d6748f4cfa3c8093d8180a41d876555df96f02323a8ce499e3f77124a6731e432e0bb818c6095a2ff4b1a6bfec93ab7e34166fd4ad289da8f6ee0e1487c8b
```

Reading (the example body above, signed):

```
eyJhbGciOiJFUzI1NiJ9
eyJ2IjoxLCJub2RlIjoibm9kZS0wMSIsImJvb3QiOjMsInNlcSI6NTEyMDQsInRzIjoxNzk0MjEyMzQ1Njc4LCJ1cF9tcyI6OTAxNTAwMCwicF9ocGEiOjEwMDkuODQyLCJ0ZW1wX2MiOjIxLjYzLCJ0aWx0X2RlZyI6MC4yLCJhcm1lZCI6dHJ1ZSwidGFtcGVyIjpmYWxzZX0
79JZIcLpTQR-cMv1iXUeVfQDEGKlNfoQWRvPJ54WUW_OWepNvoyNfQ2EKcshod4fhh4ihmtpaWsPHzcFV6UQnQ
```

Server public key:

```
-----BEGIN PUBLIC KEY-----
MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE4O51SStUBhvr+PwJDMJmDV0yEM1c
7/T/G4/w9jh6d4kaTzrkgx3xSqQ49U2o01L0hbVWci2GqxjlBCe902iGtg==
-----END PUBLIC KEY-----
```

Ack (the example ack above, signed):

```
eyJhbGciOiJFUzI1NiJ9
eyJ2IjoxLCJub2RlIjoibm9kZS0wMSIsImJvb3QiOjMsInNlcSI6NTEyMDQsInN0YXRlIjoib2sifQ
EkiJSiIIuvJjkneexUCaHATjnLH2OgIal0Glktg9XL3spkVc2J1YJJxLvfq8OP9UQ4VBHR19S5RyQBf1N3BvRQ
```

## Considered and not chosen

- The body as an escaped JSON string inside a JSON wrapper: readable, but a format of our own that no library on any side knows.
- COSE with CBOR: smaller, but every side would need CBOR code, for no gain at 315 bytes every 5 s.
- The signature in MQTT 5 user properties: ties the format to MQTT 5 on every side and every broker, while a JWS works the same over any transport, in the flash buffer, and in InfluxDB.
- An unsigned ack behind broker access rules: free broker tiers may not offer per-topic permissions, and a node login read out of flash could then publish acks.
- A `ts` that may be null before NTP, with the server working the time out from `up_ms`: it keeps readings from before the first clock sync, but adds a hold-and-fill path on the server for a rare case.
- A last-will "offline" topic: unsigned, so it proves nothing; `stale` already covers a silent node.
- The ATECC608A's monotonic counter instead of an NVS boot counter: it survives a flash erase, but whether it works with our chip configuration is known only in step 4.
- Leaving drone state unsigned: simpler, but then anyone with a broker login could hide a ceiling alert.
- The node state and altitude to the laptop unsigned, behind broker access rules: the same reason the ack is signed.
- The ceiling alert on its own topic: a lost alert message and a delivered height could then disagree. In the altitude message, both arrive or neither does.
- Node state only when it changes: one lost message would leave the laptop on the old state with nothing to correct it. Every 5 s, a lost one is replaced within 5 s.
- QoS 1 to the laptop: MQTT sends a message again only after a reconnect, by when a newer one is on its way, so it buys no speed for REJECTED or TAMPER.
- A battery voltage field: the node runs from a USB power bank, whose steady 5 V output says nothing about its charge, and a 5 V rail reading stays near 5 V until the bank cuts out. `up_ms` and `boot` show the node's health instead.
