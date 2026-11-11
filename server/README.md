# server

Python 3.11+ service that receives the node's readings from the MQTT broker. It gets its own virtualenv and `pyproject.toml`, and Ruff lints and formats it. Settings and credentials come from `.env` at the repo root; `.env.example` lists every key.

Filled in by step:

- Step 3: subscribe to the broker and print each message; `pyproject.toml` and `tests/` are added.
- Step 4: verify every signature against the node's public key (`NODE_PUBLIC_KEY_PATH` in `.env`); drop and count messages without a valid signature.
- Step 5: write the readings to InfluxDB; compute drone altitude (drone barometer minus node reference, as in `docs/data-schema.md`) and raise the ceiling alert, using drone readings replayed from recorded Tello flights (part of the vertical slice).
- Step 7: take the drone's live, signed state instead of the replayed readings, and send node state, corrected height, and the ceiling alert to the drone laptop.

Host-side logic such as the signature check and the altitude math is tested off the device, in `tests/`.

Run instructions: added in step 3.
