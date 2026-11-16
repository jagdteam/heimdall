# heimdall

Heimdall is the CS244P IoT project: a fixed ESP32 node that publishes a signed barometric reference over MQTT with TLS, so an indoor drone with no GPS can know its altitude.

Read `README.md` first. Follow `CONTRIBUTING.md`; every rule in it applies to agents too.

## Rules for AI coding agents

- Follow the order of work in `README.md` (Status). Each side of the build (the node; the server and infra) takes its own steps in order and never starts a step before its own previous one is done. A side may start its part of the next step early only if it needs nothing unfinished from the other side (decision 0004 in the team brain). The exception: InfluxDB and Grafana (HMDL-30) and the dashboard (HMDL-34) start before the server's step 4, tested on fake readings (decision 0012 in the team brain). Vision work in `drone/` may start once the Progress Report is in (2026-11-13); drone pilot work and the rest of step 7 wait until the full vertical slice (step 5) runs end to end on our own bench from a fresh clone (decision 0011 in the team brain).
- Only `gjallarhorn/` talks to the Tello. Never add code elsewhere that sends drone commands or opens the drone's state or video ports (8890, 11111); read from Gjallarhorn instead.
- Never guess pins. The kit pinout lives in the team brain (`architecture/kit-pinout.md` there). If a pin is missing or marked unconfirmed there, stop and ask giuseppi, who owns that note.
- Never commit credentials, and never put a real token in an example file, even for testing.
- No AI attribution, no co-author trailers, and no em dashes, in commits, pull requests, issues, code, or docs.
- Commit titles are one line, `[TAG] : Description` (tags in CONTRIBUTING.md).
- No targeting or weapons language; "track" only as the TAK term for a detected entity.
- A choice an agent makes counts as the call of the person whose agent it is. Do not make a call that person has not made; ask them.
- Push, open a pull request, merge, deploy, or start a paid run only on that person's explicit yes.

## Team brain

The mission, rules, decisions, owners, plans, and kit pinout live in the team brain: the private repo `jagdteam/heimdall-brain`. Clone it next to your other brains, for example at `~/brains/heimdall`, then start at its `INDEX.md` and `constraints.md`.

## Issue Log

Significant bugs found and discussed, newest first, with the date found, the date resolved (or Open), and how.

- **Any broker login could take over the server's session (HMDL-62).** Found 2026-11-14. Resolved: Open until PR merges. The broker let a client choose any client id, so the node's login, whose password sits in its flash, could connect as `heimdall-server`, push the real server off, and lose the readings queued for it. Resolution: `use_username_as_clientid true` in `infra/mosquitto/mosquitto.conf` names each session after its login; the server's client id is now its login, `server`; `infra/tests/test-broker.sh` checks that a reading queued for the server survives another login using its id.
