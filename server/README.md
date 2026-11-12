# server

Python 3.11+ service that receives the node's readings from the MQTT broker. It gets its own virtualenv and `pyproject.toml`, and Ruff lints and formats it. Settings and credentials come from `.env` at the repo root; `.env.example` lists every key.

Filled in by step:

- Step 3: subscribe to the broker and print each message; `pyproject.toml` and `tests/` are added.
- Step 4: verify every signature against the node's public key (`NODE_PUBLIC_KEY_PATH` in `.env`); drop and count messages without a valid signature.
- Step 5: write the readings to InfluxDB; work out each node's state and send it in a signed ack; compute drone altitude (drone barometer minus node reference, as in `docs/data-schema.md`) and raise the ceiling alert, using drone readings replayed from recorded Tello flights (part of the vertical slice).
- Step 7: take the drone's live, signed state instead of the replayed readings, and send node state, corrected height, and the ceiling alert to the drone laptop.

Host-side logic such as the signature check and the altitude math is tested off the device, in `tests/`.

## Set up

Once per clone, from this folder, make the virtualenv with Python 3.11 or newer (`python3 --version`) and install the server with its development tools:

```
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## Configure

The server reads `.env` at the repo root. It needs these keys, and refuses to start while any is empty or still the `.env.example` placeholder. It always logs in as `server`, the only login the broker's access rules give the readings to.

| Key | Value |
|---|---|
| `MQTT_HOST` | The broker's machine: `localhost` when it runs on this one |
| `MQTT_PORT` | `8883` |
| `MQTT_PASSWORD` | The same value the broker's machine has in its `.env`: letters and digits only |
| `MQTT_CA_FILE` | `infra/certs/ca.crt`, copied from the broker's machine when it is another one |
| `NODE_PUBLIC_KEY_PATH` | `keys/node-01.pub`, the node's public key, exported from its chip in step 4 and named after the node |
| `SERVER_PRIVATE_KEY_PATH` | `keys/server.pem`, the server's own private key, which signs every ack (see Make the server's key) |

The `reset-node` command below needs only the InfluxDB keys, refused the same way:

| Key | Value |
|---|---|
| `INFLUXDB_URL` | `http://localhost:8086`: InfluxDB listens on this machine's loopback only, so the server runs next to it |
| `INFLUXDB_TOKEN` | The server's token, which can read and write the bucket and nothing else, made with the command in `infra/README.md` (step 4) |
| `INFLUXDB_ORG` | `heimdall` |
| `INFLUXDB_BUCKET` | `heimdall` |

## Run

Start the broker first (`infra/README.md`), then from this folder:

```
.venv/bin/python -m heimdall_server
```

Every reading goes through the seven checks in `docs/data-schema.md` (Server checks), in order: `unknown_id`, `malformed`, `bad_signature`, `bad_body`, `duplicate`, `replay`, `bad_time`. One that passes prints as one line:

```
accepted node-01 boot 3 seq 51204 at 2026-11-09T08:19:05.678+00:00 p_hpa 1009.842 temp_c 21.63 tilt_deg 0.2 armed true tamper false, acked ok
```

Each accepted reading gets one ack on `heimdall/v1/node/<node>/ack` (QoS 0, not retained), signed with the server's key, carrying the node's state worked out right after that reading (`docs/data-schema.md`, Ack and Node state). The node shows REF OK only while it holds a valid ack with state `ok`. A dropped message gets no ack.

One that fails is dropped and logged with the first check it failed, why, and how many of those its node has had since the server started:

```
server: WARNING dropped a message from node-01: bad_signature (the signature does not verify; 1 bad_signature from it so far)
```

A message on the topic of a node with no key counts against `unknown`. Every 5 s the server works out each node's state, the first of these that matches: `rejecting` (a message on its topic dropped in the last 60 s, except a `duplicate`), `tamper`, `stale` (newest reading more than 15 s old, or none since the server started), `unarmed`, `ok`. It logs each node's first state and every change, such as `server: INFO node-01 state: ok`. Nothing in a message reaches the terminal unescaped: anything that is not plain printable text shows as `\xNN`. Until step 5 stores readings, the last accepted `(boot, seq)` is kept in memory only, so a restart forgets it. Log lines go to stderr and start with `server:`. Stop it with Ctrl-C.

Readings that arrive while the server is stopped are kept by the broker and checked when it starts again, once it has run at least once. When the connection drops, it logs each failed reconnect and keeps trying. It stops with an error, rather than retrying, when the broker refuses its password, when the broker's certificate does not check out against `MQTT_CA_FILE` (at start or on a reconnect), or when another copy of the server logs in: run one server per broker. Use `--env-file PATH` to read another env file.

## Make the server's key

The server signs every ack with its own P-256 key, so nobody else with a broker login can light a node's green LED. Make it once, on the machine the server runs on, from this folder:

```
.venv/bin/python -m heimdall_server make-server-key
```

It writes the private key to `SERVER_PRIVATE_KEY_PATH`, readable by this user only, and the public key to `keys/server.pub` at the repo root. Commit `keys/server.pub`: the node's firmware is built with it. Never commit or copy the private key anywhere but a backup only you can open (git ignores `*.pem`, and the hooks refuse a private key). The command never replaces a key that is there: a new key would need new firmware on every node, so it refuses and changes nothing. If the private key is ever lost or leaks, delete both files, run the command again, commit the new `keys/server.pub`, and rebuild the node firmware with it.

## Reset a node after a flash erase

Erasing the node's flash starts its boot counter over at 1, and the server would drop every reading after that as a replay of an older one. So before the node comes back, record the reset (`docs/data-schema.md`, Server checks): from then on the server counts only readings taken after it, and drops any reading taken before it, so nothing from before the erase can be replayed. The history stays in InfluxDB.

1. Unplug the node, so it sends nothing more, and stop the server with Ctrl-C. Once the server stores readings (step 5), it reads each node's latest reset when it starts, so a running server would not see a new one. Until then the command only records the reset.
2. Wait one minute, then from this folder, with the node's id and why:

   ```
   .venv/bin/python -m heimdall_server reset-node node-01 --reason "flash erased"
   ```

   It prints `reset node-01 at 2026-11-12T01:30:00.000+00:00 (flash erased)` once InfluxDB has it. If InfluxDB cannot be reached or an InfluxDB key is missing, it prints an error and exits 1: the reset was not recorded, so fix that and run it again. A node id outside `a-z`, `0-9`, and `-`, or a reason that is empty or more than one line, exits 2 and records nothing.

   Why the node stays off and you wait: the server counts any reading stamped after the reset as new, and it accepts readings stamped up to 60 s ahead of its own clock. A reading from before the erase stamped after the reset would count as the newest, and every reading after the erase, with its boot counter back at 1, would then drop as a replay until the next reset.
3. Erase and flash the node now if you have not yet. Start the server again, then plug the node in.

## Test and lint

```
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

`tests/test_server_with_broker.py` starts its own broker from `infra/` (project `heimdall-server-test`, host port 18886, plus `heimdall-server-test-own` on 18887 for tests that stop the broker or change its certificate) with throwaway certificates and passwords, and removes it afterwards; it needs Docker running and is skipped, with the reason shown, when Docker is not. `tests/test_store.py` and `tests/test_reset_node.py` start their own InfluxDB from `infra/` (project `heimdall-server-test-influxdb`, host port 18088) with throwaway passwords, make the server's token with `infra/influxdb/server-token.sh` as `infra/README.md` does, and remove it afterwards; they also need Docker and are skipped when it is not running. `tests/fake_node.py` stands in for the node: it signs readings as `docs/data-schema.md` defines them, with a throwaway key made for each test.
