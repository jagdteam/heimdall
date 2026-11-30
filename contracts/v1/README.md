# contracts/v1

The machine-checked copy of `docs/data-schema.md` (decision 0005 in the team brain). The server's tests check every file here against the doc and against the server's own checks, so a drift between the node, the server, and the drone laptop fails a test instead of showing up on the bench.

`docs/data-schema.md` wins a disagreement: when they differ, fix this folder.

| Path | Holds |
|---|---|
| `schemas/` | One JSON Schema (draft 2020-12) per message body: `reading`, `ack`, `drone-state`, and the two the server sends the drone laptop, `node-state` and `drone-altitude`. Field names, types, and required fields are the doc's tables. Every field is required, so a signed ack cannot pass as a node state or the other way round. Unknown fields are allowed, since receivers ignore them. |
| `vectors/` | The doc's Test vector: the signed reading and ack, and their throwaway public keys (`node-01.pub`, `server.pub`). |
| `broken/` | At least one broken reading (or short sequence) per server reject reason, each named `<reason>-<what>.json` (such as `bad_time-61s-ahead.json`), and the throwaway public key that signed them (`node-01.pub`). |

Signed messages are stored as their three parts (header, body, signature), one per line in `vectors/` and as a list in `broken/`. Join them with `.` to get the message. Secret scanners such as gitleaks read a whole compact message as a login token, so no file holds one joined.

No private key is kept anywhere. `server/tests/make_broken_contracts.py` makes a fresh throwaway key, rewrites every case in `broken/` and its `node-01.pub`, and drops the private key when it exits. To change a case, change it there and run, from `server/`:

```
.venv/bin/python -m tests.make_broken_contracts
```

Each case file gives the `reason` the server must drop it for, a short name for what is wrong (`what`, the rest of its file name) and a sentence on it (`about`), the `topic`, the server clock (`now_ms`), the node's latest `node_reset` (`reset_ms`, or `null` for none), any messages the server must accept first (`before`), and the `message` it drops. To add a second case for a reason, add it in the script with a new `what`.

## What a schema cannot check

- `1010` and `1010.000` are the same number to JSON Schema, and `3.0` counts as an integer. The server is stricter: an integer field must be written without a decimal point, and it writes every decimal field to InfluxDB as a float. Only the signed fixtures and the server's tests catch these: `broken/bad_body-float-seq.json` is a signed reading with `"seq":51204.0`, which the reading schema accepts and the server drops.
- The body bytes: ASCII, no spaces, and signed exactly as sent. The signed fixtures check those, not the schemas.

## Tests

From `server/`, with its virtualenv set up (`server/README.md`):

```
.venv/bin/python -m pytest tests/test_contracts.py tests/test_contracts_match_doc.py
```

`test_contracts_match_doc.py` reads the doc's tables, example bodies, and Test vector and compares them with this folder. `test_contracts.py` runs the server's own checks (`checks.py`, `jws.py`) on every fixture and on the fake node's readings. CI runs both on every pull request that changes `server/`, `contracts/`, or `docs/data-schema.md`.
