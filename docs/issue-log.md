# Issue log

Significant bugs found and discussed, newest first: when each was found, when it was resolved (or Open), and how.

## The calibration passed clips that cannot pin the focal length down (HMDL-84)

- Found: 2026-11-27, by giuseppi's agent, calibrating the 2026-11-24 clip C1, which had passed at 0.34 px.
- Resolved: Open until this PR merges and C is filmed again with real tilts.
- The problem: the only check was a reprojection error under 0.5 px. In C1 the board was never tilted past 13 degrees, and nearly face-on views fit almost any focal length with a tiny error. Refitting on random sets of its views gave focal lengths from 59 to 1892 px. The run on 11-24, before #58 spread the views across the clip, wrote 66 px; main gave about 1070 px. Both passed. A model like that would have put every depth and map distance wrong by a large factor.
- The fix: the calibration also refits on halves of the views and needs the focal length within 5%, and needs the board tilted 30 degrees or more in at least 3 views. It writes the model only when all three checks pass, and says which failed otherwise. Decision 0007 step 2 now says the same. On the 11-24 clips, C1 fails with a 93% spread and 0 tilted views, and C2 fails with a 1.06 px error and a 20% spread.

## A button press after a tamper turned the node ok again (HMDL-63)

- Found: 2026-11-23, in review of the tamper button behaviour.
- Resolved: 2026-11-23, by the pull request for HMDL-63.
- The problem: a short press re-arms the node and a 3 s hold disarms it, and both set `tamper` back to `false`. The server's node state looked only at the newest reading, so the next reading after a press brought the node back to `ok` (or `unarmed`), and whoever moved the node erased the evidence.
- The fix: the server holds `tamper` from the first reading that says so until an operator runs `clear-tamper`, which writes a `node_tamper_clear` point (ADR 0006). At start and at every 5 s state tick it reads the newest clear back, so a clear works without a restart, and a tamper reading at or after it keeps the node held, so a restart does not end the hold either. The clear records who ran it, and refuses a node with no key. `tests/test_tamper_hold.py` covers the state, `tests/test_live_tamper_clear.py` the clear on a running server, and `tests/test_clear_tamper.py` the command and the restart on a real InfluxDB. No node change.

## A restart forgot each node's recent drops and newest reading (HMDL-60)

- Found: 2026-11-16, in review of #22, which added the node state and the ack.
- Resolved: 2026-11-23, by the pull request for HMDL-60.
- The problem: at start the server read back only where each node left off, not when its last counted drop was or its newest reading. A `bad_signature` drop, a restart 10 s later, and a good reading 5 s after that got an `ok` ack, though the schema keeps the node `rejecting` for 60 s. Until a node's first message after a restart, its state was `stale` with no `age_s`, even if its newest reading said `tamper`. Separately, the 5 s tick read a node's state and its reading's age under two separate locks, so a reading landing in between could store `stale` with an `age_s` of 0.1.
- The fix: `Store.position` also reads back the node's newest reading whole and its newest `node_reject` other than `duplicate`, and the state tick reads every node back before its first state. The tick takes the state and the age from one locked call. `tests/test_restart_state.py` covers the restart on a real InfluxDB, and `tests/test_state_tick.py` the 5 s cadence and the race.

## The late-flag ceiling alert test failed once when a check ran late (HMDL-87)

- Found: 2026-11-23, as a one-off failure ("inactive", expected "firing") while testing HMDL-86; it passed on a rerun.
- Resolved: 2026-11-23, on fix/HMDL-87-flaky-ceiling-alert-test.
- The problem: the test wrote one flag stamped 4 s in the past (to the second, so up to 5 s) and the rule's 15 s window leaves 5 s over the 10 s between checks. The checks run on the 10 s clock ticks and the test starts just after one, so the next check saw the flag at 14 s old and the test had 1 s to spare: any check that ran more than 1 s late (a loaded machine) found the flag already out of the window, and no later check could fire the alert. It never failed in 80 normal or CPU-loaded runs; holding Grafana still for 2.5 s across the check failed 6 of 6 with the same "inactive".
- The fix: the rule is unchanged, since a flag up to 5 s late still fires and the alert is no slower or weaker. The test now sends the flag 2 s late, which leaves about 3 s for a late check, and waits 20 s instead of 15 s for the alert. The same 2.5 s hold now passes 6 of 6.

## The dashboard's reject tiles counted harmless duplicate resends (HMDL-80)

- Found: 2026-11-21, by Johnny in review, after #41 had merged.
- Resolved: 2026-11-21, by PR #51.
- The problem: "Rejected messages" and "Signatures verified" summed every `node_reject` point, including `duplicate`, which is a QoS 1 resend of a reading already stored (`docs/data-schema.md`) and not a failure. The 72 h run had 2, so both tiles would have read red at the checkoff for nothing.
- The fix: both tiles leave out `duplicate`, as the node state's `rejecting` already did. "Readings accepted and rejected" still shows it by reason. The dashboard tests now write duplicates and expect neither tile to count them.

## The first dashboard test could query Grafana before it had loaded (HMDL-79)

- Found: 2026-11-18, as a one-off CI failure on #40 ("exited 404, expected 200") that passed on a rerun; diagnosed 2026-11-21.
- Resolved: 2026-11-21, by PR #50.
- The problem: the infra test stack counted as ready once Grafana's `/api/health` answered, but Grafana kept loading its admin login, data source, and dashboard for a few seconds after. Reproduced locally: right after start, queries got 500 then 404 for about a second in one start, and 401 for over 12 s in another.
- The fix: `start_test_stack` in `infra/tests/stack-helpers.sh` now waits until a query on the data source and the dashboard both answer 200, or fails after 60 s with the last status codes. The compose file and the running stack are unchanged.

## The gap report missed single missed readings and quick reboots (HMDL-76)

- Found: 2026-11-21, by Johnny in review of #44, against two real ones in the 72 h run (boot 127, seq 6825 and 16367).
- Resolved: 2026-11-21, in PR #44 before it merged.
- The problem: the report listed only stretches over 15 s between readings, and worked out `seq-jump` and `reboot` only inside those, so a single missed reading (a 10 s gap) or a quick reboot got no line and no cause.
- The fix: every seq jump and boot change between neighbouring readings is listed whatever the time gap; short ones do not count against uptime, and a long gap holding one stays a single entry. Checked on 72 h of made-up data on 2026-11-22: every planted gap was found, in 0.6 s.

## Any broker login could take over the server's session (HMDL-62)

- Found: 2026-11-14, in a review of the whole repo; confirmed on a test broker.
- Resolved: by PR #33.
- The problem: the broker let a client choose any client id. The node's login, whose password sits in its flash, could connect as `heimdall-server`, push the real server off (it stops by design), and empty the readings the broker was holding for it. That broke the promise that the broker keeps every reading the server has not stored.
- The fix: `use_username_as_clientid true` in `infra/mosquitto/mosquitto.conf` names each session after its login, so a login can only reach its own session. The server's client id is now its login, `server`. `infra/tests/test-broker.sh` checks that a reading queued for the offline server, and one sent after, still reach it after `node-01` connects with the server's id.
- What it changed: one login now means one connection at a time. The test harness and the fake node were changed to match (one connection per node; the brokers' readiness checks log in as `tello-01`, so they never touch the server's session). A broker that ran before the fix needs its queue cleared once (`infra/README.md`).
