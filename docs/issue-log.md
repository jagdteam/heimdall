# Issue log

Significant bugs found and discussed, newest first: when each was found, when it was resolved (or Open), and how.

## Any broker login could take over the server's session (HMDL-62)

- Found: 2026-11-14, in a review of the whole repo; confirmed on a test broker.
- Resolved: by PR #33.
- The problem: the broker let a client choose any client id. The node's login, whose password sits in its flash, could connect as `heimdall-server`, push the real server off (it stops by design), and empty the readings the broker was holding for it. That broke the promise that the broker keeps every reading the server has not stored.
- The fix: `use_username_as_clientid true` in `infra/mosquitto/mosquitto.conf` names each session after its login, so a login can only reach its own session. The server's client id is now its login, `server`. `infra/tests/test-broker.sh` checks that a reading queued for the offline server, and one sent after, still reach it after `node-01` connects with the server's id.
- What it changed: one login now means one connection at a time. The test harness and the fake node were changed to match (one connection per node; the brokers' readiness checks log in as `tello-01`, so they never touch the server's session). A broker that ran before the fix needs its queue cleared once (`infra/README.md`).
