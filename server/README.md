# server

Python 3.11+ service that receives the node's readings from the MQTT broker. It gets its own virtualenv and `pyproject.toml`, and Ruff lints and formats it. Settings and credentials come from `.env` at the repo root; `.env.example` lists every key.

Filled in by step:

- Step 3: subscribe to the broker and print each message; `pyproject.toml` and `tests/` are added.
- Step 4: verify every signature against the node's public key (`NODE_PUBLIC_KEY_PATH` in `.env`); drop and count messages without a valid signature.
- Step 5: write the readings to InfluxDB (part of the vertical slice).

The server also computes drone altitude (drone barometer minus node reference) and raises a ceiling alert. The order of work does not yet say which step adds these.

Host-side logic such as the signature check and the altitude math is tested off the device, in `tests/`.

## Set up

Once per clone, from this folder, make the virtualenv and install the server with its development tools:

```
python3.11 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## Configure

The server reads `.env` at the repo root. It needs these keys, and refuses to start while any is empty or still the `.env.example` placeholder:

| Key | Value |
|---|---|
| `MQTT_HOST` | The broker's machine: `localhost` when it runs on this one |
| `MQTT_PORT` | `8883` |
| `MQTT_USERNAME` | `server`: the broker's access rules name this login |
| `MQTT_PASSWORD` | The same value the broker's machine has in its `.env` |
| `MQTT_CA_FILE` | `infra/certs/ca.crt`, copied from the broker's machine when it is another one |

## Run

Start the broker first (`infra/README.md`), then from this folder:

```
.venv/bin/python -m heimdall_server
```

Each reading prints as one line, the topic then the message, such as `heimdall/v1/node/node-01/reading eyJhbGciOiJFUzI1NiJ9....`. Anything in a message that is not plain printable text prints escaped as `\xNN`, so a message cannot send the terminal control codes. Log lines go to stderr and start with `server:`. Stop it with Ctrl-C.

Readings that arrive while the server is stopped are kept by the broker and printed when it starts again, once it has run at least once. It stops with an error, rather than retrying, when the broker refuses its password or its certificate does not check out against `MQTT_CA_FILE`. Use `--env-file PATH` to read another env file.

## Test and lint

```
.venv/bin/pytest
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

`tests/test_server_with_broker.py` starts its own broker from `infra/` (project `heimdall-server-test`, host port 18886) with throwaway certificates and passwords, and removes it afterwards; it needs Docker running and is skipped, with the reason shown, when Docker is not. `tests/fake_node.py` stands in for the node: it signs readings as `docs/data-schema.md` defines them, with a throwaway key made for each test.
