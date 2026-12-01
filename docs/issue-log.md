# Issue log

Significant bugs found and discussed, newest first: when each was found, when it was resolved (or Open), and how.

## The live beacon finder test failed on a busy Mac (HMDL-93)

- Found: 2026-11-30, by Giuseppi on the flying Mac (failed every run); diagnosed the same evening on Barbatos, where it passed.
- Resolved: 2026-11-30, on `feature/HMDL-93-beacon-finder`.
- The problem: `test_the_running_command_sends_signed_beacon_messages_from_relayed_video` slept 1/30 s after each frame, so every late wake-up added up. On the Mac the video went out at about 23 fps, the 2 Hz blink looked like 1.5 Hz, and the finder (which only accepts 2 Hz) found it in 14 of 60 messages, not in the last one. Replaying at fixed rates on Barbatos: 25 fps and up pass, 24 fps flickers, 23 fps gives the Mac's pattern, 21 fps never finds it. Live flights are not affected: the Tello sends in real time, and tonight's flights found the beacon in 95 to 97% of frames.
- The fix: the test sends frame i at start + i/30 by the clock, so late wake-ups no longer add up. Checked with every sleep made 30% long: the old test failed, the new one passes. The finder is unchanged.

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
