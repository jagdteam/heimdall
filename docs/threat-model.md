# Threat model

What Heimdall protects, who could attack it and how, what stops each attack, and the risks we accept with the reason. It covers the graded system (the node, the broker, the server, InfluxDB and Grafana), then the ungraded drone side.

It gathers what the team already wrote down: the STRIDE table from our Final Report's threat model section, the decision records in `docs/adr/`, and the repo audit of 2026-12-03, which found no credentials, keys, private network details or recordings anywhere in the code, its history, its branches or its pull requests.

## What we protect

- The node's reference reading. The drone's true height and the ceiling alert depend on it, so the server must be able to tell that each reading came from node-01, unchanged, and is not an old one sent again.
- The node's signing key, slot 0 of the ATECC608A (ADR 0004, ADR 0014).
- The logins and keys: the broker passwords, the server's private key that signs every ack, the InfluxDB token and the Grafana admin login. None is in git; each lives in the gitignored `.env`, `node/include/secrets.h` or `keys/*.pem`.
- The reading history in InfluxDB.

## Trust boundaries

| Link | What crosses it | What protects it |
|---|---|---|
| Node to broker, over Wi-Fi | Signed readings out, signed acks back | MQTT over TLS 1.2 on 8883 only, with 1883 closed. The node checks the broker's certificate against our CA and by its DNS name (ADR 0010). Each client has its own login and topic rules (`infra/mosquitto/acl`). |
| Broker to server | Readings to the server, acks to the node | TLS, the server's own login. A reading is confirmed only after it is stored (ADR 0012). |
| Server to InfluxDB and Grafana | Stored points, dashboard reads | 127.0.0.1 only, never on the network (ADR 0011). Each needs a token or a login. |
| Drone laptop to broker | The drone's signed state | TLS, the `tello-01` login, which may publish only its own drone state. |
| Hands on the node | Its flash, its USB port, its button | Arming is only the physical button; a tilt or bump trips tamper. See Accepted risks. |

## STRIDE

From the Final Report's threat model section, one concrete row per letter:

| | Threat | Where | Mitigation, or why we accept it |
|---|---|---|---|
| S, Spoofing | A fake node, or anyone with a broker login, publishes readings as node-01 | Node to broker to server | Each client has its own login and may publish only its own topic. Every reading is signed inside the ATECC608A, whose private key never leaves the chip. The server drops and counts unknown ids and bad signatures (ADR 0004). |
| T, Tampering | A reading changed in transit or in the flash buffer, or the node moved so its reference is wrong | Wi-Fi link, broker, flash buffer, node position | TLS 1.2 only, plaintext port 1883 closed. The signature covers the exact body bytes, so any change fails. A bump sets a tamper flag, saved in flash and sent in every reading until re-armed with the button, and the server holds the node `tamper` until an operator clears it (ADR 0006). |
| R, Repudiation | No proof later that a stored reading came from the node, or an old reading replayed as new | Server and InfluxDB | Every stored reading keeps its whole signed message, so it can be verified again at any time. The server drops replays and duplicates by `(boot, seq)` and time, and records deliberate resets. |
| I, Information disclosure | Credentials leaked from the repo, sniffed on the network, or read out of the node's flash | Git repo, Wi-Fi, node firmware | No credentials in git (`.env` and `secrets.h` ignored; the git hooks run our secret check, and CI also runs gitleaks). TLS only. A node login read from flash can publish only that node's readings, which fail without the chip's signature. InfluxDB and Grafana listen only on the server's machine. Open: the Wi-Fi password in flash is readable by someone holding the board. No TAK map server was built (HMDL-17); ADR 0003 requires it to accept only TLS, never plain TCP 8087, once it is added. |
| D, Denial of service | Wi-Fi drops, broker or server outages, or junk messages flooding the server | Wi-Fi, broker, server | The broker keeps the server's session and queues up to 60,000 readings (over 83 h). The node buffers signed readings in flash, and a watchdog reboots it if it stalls. Junk fails the signature check; a silent node shows as stale within 15 s. Readings are confirmed to the broker only after they are stored (ADR 0012). Open: one machine runs the broker, server and database. |
| E, Elevation of privilege | A login used beyond its role, such as the node acking itself to turn REF OK on, or a command sent to the node | Broker topic rules, node ack handling | Topic rules: the node cannot ack itself, the server cannot publish readings, and the drone laptop (`tello-01`) may publish only its own drone state and read node readings. The server's check of each drone state against `tello-01`'s public key is in #62, not merged. Acks are signed with the server's private key, and only its public key is in the node. The node acts on nothing but its own signed ack, and arming is only the physical button. |

## What the system never does

- No plaintext traffic on the network: TLS only, on 8883.
- No unauthenticated commands: the node acts only on its own signed ack, arming is the physical button, and the node never steers the drone (ADR 0007).
- No unsigned updates: firmware loads only over USB; there is no over-the-air update code.
- No credentials in the repo: the secret check, gitleaks in CI, and since 2026-12-03 GitHub secret scanning with push protection. The broker refuses short or placeholder passwords at start.

## Accepted risks

| Risk | Why we accept it | What would close it |
|---|---|---|
| Someone holding the board reads the Wi-Fi and MQTT passwords out of its flash over USB: the ESP32's flash is not encrypted. | Accepted in our design review. The `node-01` login can publish only on node-01's reading topic, and a reading without the chip's signature is dropped. | ESP32 flash encryption at provisioning, next to locking the chip. It burns eFuses, one way, per board. |
| Someone holding the board flashes their own firmware, since nothing checks it at boot (no secure boot). The chip signs any digest it is handed, so that firmware can send signed, made-up readings with `tamper` false. The key itself never leaves the chip. | It needs the board in hand, and our own firmware's tamper alarm trips when the board is handled while armed. | Secure boot, so only firmware we signed can start, together with flash encryption. |
| The boot counter and the arm record sit in the same plain flash. | Same as above: it needs the board in hand. | Flash encryption. |
| The node sets its clock from public NTP, which is not authenticated (HMDL-64). Someone on the network who shifts it gets readings dropped as `bad_time` (more than 60 s ahead or 7 days old), or stored at wrong times. | The 72 h run's network had internet, NTP set the clock on every boot, and the server rejected no reading as `bad_time`. | The server puts its signed time in each ack, which the node already checks. A smaller step is our own NTP server on the server's machine. |
| A tamper tripped and re-armed between two readings (5 s) never reaches the server. | The server holds every tamper it sees until an operator clears it (ADR 0006), so a re-arm no longer hides one. | An arm counter in flash, sent in every reading (ADR 0006, option 2). |
| A stolen broker login. | One session per login, so a login cannot take over another's session. Each login is limited to its own topics, and readings and acks still need the chip's or the server's signature. | Not planned. |
| One machine runs the broker, the server and InfluxDB. | The 72 h run on it had 100% uptime and 0 reboots. | A hosted machine at 100 nodes, a broker cluster at 1,000 (Final Report, production readiness). |
| InfluxDB and Grafana use plain HTTP. | Only on 127.0.0.1, so it never leaves the machine (ADR 0011). | Nothing needed while they stay on loopback. |
| `infra/prep-windows-run-machine.ps1` opens TCP 8883 (and UDP 5353 for mDNS) on every Windows network profile, from any address. | The node must reach the broker on a campus network that Windows calls Public. A connection still needs TLS and a per-login password. | Limit the rules to the local subnet. |
| The git hooks run only on a clone that turned them on, and CI scans after a push. | GitHub secret scanning with push protection now stops a known secret before it lands. | Nothing more needed. |

## The drone side (ungraded)

- The Tello's own Wi-Fi has no password, so anyone in range can join it. Accepted in our design review, since it is on the ungraded side.
- Only Gjallarhorn talks to the Tello. Its UDP sockets listen on every interface but drop any datagram not from the drone's address.
- The drone's state reaches the server signed with the laptop's own key (`tello-01`); the live path is #62 and #69, not merged.
- On the open drone branches, the vision code's messages to Gjallarhorn are HMAC-signed, accepted only on 127.0.0.1, and checked for age and order.
- The people-count and depth models download on first use with no pinned version.
- The TAK map server was never built (HMDL-17). ADR 0003 requires it to accept only TLS when it is.
