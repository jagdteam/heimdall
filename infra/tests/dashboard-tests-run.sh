#!/usr/bin/env bash
# The 72 h run section of the dashboard tests in test-dashboard.sh, sourced by
# it after dashboard-helpers.sh: the history panels and their gaps, the
# reboot, signature, and reject counts, the readings received, the reference
# drift, the data freshness, and the readings per hour.
#
# Defines test_ functions only; test-dashboard.sh starts the stack and runs
# them in name order, whichever file defines them. Several of them rely on that
# order (see the comments on the Reboots and Rejected messages tests).

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# $status and $ran are set here and read by the helpers, and $OUT and
# $DASHBOARD_FILE are set elsewhere (SC2034: "appears unused", SC2154:
# "referenced but not assigned").
# shellcheck disable=SC2329,SC2034,SC2154

# The history never draws a line across readings more than 15 s apart, so a
# stopped node shows as a gap, not a flat line.
test_history_breaks_the_line_at_a_gap() {
  ran="the \"Reference pressure history\" panel's settings"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panel = next(p for p in json.load(open(sys.argv[1]))["panels"] if p["title"] == "Reference pressure history")
custom = panel["fieldConfig"]["defaults"]["custom"]
print(f"spanNulls={custom['spanNulls']} insertNulls={custom['insertNulls']}")
EOF
  assert_output "spanNulls=False insertNulls=15000"
}

# The 72 h run's history panels each show the field they read: temperature,
# tilt, and uptime in hours.
test_run_history_panels_show_their_readings() {
  write_now 'node_reading,node=node-01 p_hpa=1010.0,temp_c=21.625,tilt_deg=0.375,up_ms=9000000i,boot=5i,seq=1i'
  query_panel "Temperature history"
  assert_status 200
  assert_output_has "21.625"
  query_panel "Tilt history"
  assert_status 200
  assert_output_has "0.375"
  query_panel "Uptime"
  assert_status 200
  assert_output_has "2.5"
}

# Every history panel the run is graded on breaks its line where readings stop
# for more than 15 s, so a gap in the run never passes for data.
test_run_history_panels_break_the_line_at_a_gap() {
  ran="the run history panels' gap settings"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panels = {p["title"]: p for p in json.load(open(sys.argv[1]))["panels"]}
for title in ("Temperature history", "Tilt history", "Uptime"):
    custom = panels[title]["fieldConfig"]["defaults"]["custom"]
    print(f"{title}: spanNulls={custom['spanNulls']} insertNulls={custom['insertNulls']}")
EOF
  assert_output "Temperature history: spanNulls=False insertNulls=15000" \
    "Tilt history: spanNulls=False insertNulls=15000" \
    "Uptime: spanNulls=False insertNulls=15000"
}

# Reboots counts how many times the boot number went up in the time shown:
# boot 40 then 43 is 3 reboots. Tests run in name order, so no earlier test
# has written a boot number.
test_reboots_counts_boot_numbers_in_the_range() {
  write_now 'node_reading,node=node-01 p_hpa=1010.0,temp_c=21.0,up_ms=1000i,boot=40i,seq=1i'
  write_now 'node_reading,node=node-01 p_hpa=1010.0,temp_c=21.0,up_ms=1000i,boot=43i,seq=1i'
  query_panel "Reboots"
  assert_status 200
  ran="the \"Reboots\" panel's value"
  python3 -c 'import json, sys
frames = json.load(open(sys.argv[1]))["results"]["A"]["frames"]
print(" ".join(str(v) for f in frames for v in f["data"]["values"][1]))' "$OUT" > "$OUT.values" 2>&1
  mv "$OUT.values" "$OUT"
  assert_output "3"
}

# The signature panel shows accepted readings and each reject reason as its
# own series, so a burst of bad signatures stands apart from replays.
test_signature_panel_shows_accepted_and_each_reject_reason() {
  write_now 'node_reading,node=node-01 p_hpa=1010.0,temp_c=21.0,up_ms=1000i,boot=50i,seq=1i'
  write_now 'node_reject,node=node-01,reason=bad_signature count=1i'
  write_now 'node_reject,node=node-01,reason=replay count=1i'
  query_panel "Readings accepted and rejected"
  assert_status 200
  assert_output_has "Accepted"
  assert_output_has "bad_signature"
  assert_output_has "replay"
  ran="the \"Readings accepted and rejected\" panel's stacking"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panel = next(p for p in json.load(open(sys.argv[1]))["panels"] if p["title"] == "Readings accepted and rejected")
print(panel["fieldConfig"]["defaults"]["custom"]["stacking"]["mode"])
EOF
  # Stacked, so a reject bar sits on top of the accepted bar, never behind it.
  assert_output "normal"
}

# The state history uses the same labels and colors as the live state panel,
# for every state the server sets, and shows a gap when the server stops.
test_state_history_matches_the_live_state_panel() {
  ran="the \"Node state history\" panel's mappings and gap setting"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panels = {p["title"]: p for p in json.load(open(sys.argv[1]))["panels"]}
live = panels["Node state"]["fieldConfig"]["defaults"]["mappings"]
history = panels["Node state history"]["fieldConfig"]["defaults"]
print("same mappings" if history["mappings"] == live else "different mappings")
print(f"insertNulls={history['custom']['insertNulls']}")
EOF
  assert_output "same mappings" "insertNulls=15000"
  write_now 'node_state,node=node-01 state="rejecting",age_s=1i'
  query_panel "Node state history"
  assert_status 200
  assert_output_has '"rejecting"'
}

# Signatures verified is accepted readings over accepted readings plus
# rejected messages, as a percentage, worked out from the stored counts.
test_signatures_verified_is_accepted_over_accepted_plus_rejected() {
  local accepted rejected
  write_now 'node_reading,node=node-01 p_hpa=1010.0,seq=70i'
  write_now 'node_reject,node=node-01,reason=bad_signature count=1i'
  influxql_number accepted "SELECT count(\"seq\") FROM \"node_reading\" WHERE \"node\" = 'node-01' AND time > now() - 1h"
  influxql_number rejected "SELECT sum(\"count\") FROM \"node_reject\" WHERE \"reason\" != 'duplicate' AND time > now() - 1h"
  query_panel "Signatures verified"
  assert_status 200
  query_values E
  ran="the \"Signatures verified\" panel's percentage ($accepted accepted, $rejected rejected)"
  assert_output_near "$(python3 -c "print($accepted / ($accepted + $rejected) * 100)")"
}

# With no reject to count, Rejected messages has no number and shows its "0",
# Signatures verified has none and says "No rejects", and once a reject is
# written Rejected messages counts it. A duplicate is a QoS 1 resend of a
# reading already stored, not a failure, so neither tile counts it. Tests run
# in name order, and none before this one writes a reject, so this is the one
# place a stack has none.
test_rejected_messages_is_zero_without_rejects_then_counts_them() {
  write_now 'node_reading,node=node-01 p_hpa=1010.0,seq=20i'
  write_now 'node_reject,node=node-01,reason=duplicate count=3i'
  query_panel "Rejected messages"
  assert_status 200
  query_values A
  assert_output
  query_panel "Signatures verified"
  assert_status 200
  query_values E
  assert_output
  write_now 'node_reject,node=node-01,reason=replay count=2i'
  query_panel "Rejected messages"
  assert_status 200
  query_values A
  assert_output "2"
  ran="the \"Rejected messages\" panel's colors"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panels = {p["title"]: p for p in json.load(open(sys.argv[1]))["panels"]}
rejected = panels["Rejected messages"]["fieldConfig"]["defaults"]
print([(s["color"], s["value"]) for s in rejected["thresholds"]["steps"]], rejected["noValue"])
print(panels["Signatures verified"]["fieldConfig"]["defaults"]["noValue"])
EOF
  assert_output "[('green', None), ('red', 1)] 0" "No rejects"
}

# Readings received is the readings shown as a percentage of one every 5 s
# between the first and last of them. Grafana cannot hand the length of the
# time shown to an InfluxQL query, so the span is the readings' own.
test_readings_received_is_a_percentage_of_one_every_5_s() {
  local accepted span
  write_now 'node_reading,node=node-01 p_hpa=1010.0,seq=30i'
  query_influxql "SELECT \"seq\" FROM \"node_reading\" WHERE \"node\" = 'node-01' AND time > now() - 1h"
  assert_status 200
  query_values A with-times
  read -r accepted span < <(python3 -c 'import sys
lines = [int(float(line)) for line in open(sys.argv[1])]
times = lines[: len(lines) // 2]
print(len(times), max(times) - min(times))' "$OUT")
  query_panel "Readings received"
  assert_status 200
  query_values E
  # The readings were written to the nanosecond but the span is counted in
  # whole milliseconds, which moves a few readings a split second apart by 0.1 %.
  ran="the \"Readings received\" panel's percentage ($accepted readings over $span ms)"
  assert_output_near "$(python3 -c "print($accepted / ($span / 5000 + 1) * 100)")" 0.5
}

# The drift panel turns the change in mean pressure between 10 min buckets
# into the height error of a stale reference: 1 hPa up is 8.43 m too low, so
# 1000 hPa then 1001 hPa is -8.43 m. The readings are in old buckets, with no
# seq, so no other test's counts see them.
test_reference_drift_is_the_pressure_change_as_a_height_error() {
  local base
  base=$(( $(date +%s) / 600 * 600 - 2400 ))
  write_now --precision s "node_reading,node=node-01 p_hpa=1000.0 $(( base + 100 ))"
  write_now --precision s "node_reading,node=node-01 p_hpa=1001.0 $(( base + 700 ))"
  query_panel "Reference drift as height error"
  assert_status 200
  query_values A
  assert_output_near "-8.43"
  ran="the \"Reference drift as height error\" panel's unit"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panel = next(p for p in json.load(open(sys.argv[1]))["panels"] if p["title"] == "Reference drift as height error")
print(panel["fieldConfig"]["defaults"]["unit"], "8.43" in panel["description"])
EOF
  assert_output "lengthm True"
}

# Data freshness shows the age the server wrote, never joins a gap in the
# state writes, and marks 15 s, when the server calls the node stale.
test_data_freshness_shows_the_age_with_gaps_and_a_stale_line() {
  write_now 'node_state,node=node-01 state="ok",age_s=9i'
  query_panel "Data freshness"
  assert_status 200
  query_values A
  assert_output_line "9"
  ran="the \"Data freshness\" panel's settings"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panel = next(p for p in json.load(open(sys.argv[1]))["panels"] if p["title"] == "Data freshness")
defaults = panel["fieldConfig"]["defaults"]
custom = defaults["custom"]
print(f"spanNulls={custom['spanNulls']} insertNulls={custom['insertNulls']} line={custom['thresholdsStyle']['mode']}")
print([(s["color"], s["value"]) for s in defaults["thresholds"]["steps"]])
EOF
  assert_output "spanNulls=False insertNulls=15000 line=dashed" "[('green', None), ('red', 15)]"
}

# Readings per hour counts every accepted reading in an hour bar, so the bars
# add up to the readings in the time shown, and marks the 720 an hour a node
# sending every 5 s makes.
test_readings_per_hour_adds_up_to_the_readings_and_marks_720() {
  local accepted
  write_now 'node_reading,node=node-01 p_hpa=1010.0,seq=40i'
  influxql_number accepted "SELECT count(\"seq\") FROM \"node_reading\" WHERE \"node\" = 'node-01' AND time > now() - 1h"
  query_panel "Readings per hour"
  assert_status 200
  query_values A
  python3 -c 'import sys
print(sum(float(line) for line in open(sys.argv[1])))' "$OUT" > "$OUT.sum"
  mv "$OUT.sum" "$OUT"
  ran="the \"Readings per hour\" bars ($accepted readings in 1 h)"
  assert_output_near "$accepted"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panel = next(p for p in json.load(open(sys.argv[1]))["panels"] if p["title"] == "Readings per hour")
defaults = panel["fieldConfig"]["defaults"]
print(defaults["custom"]["drawStyle"], defaults["custom"]["thresholdsStyle"]["mode"],
      [s["value"] for s in defaults["thresholds"]["steps"]])
EOF
  assert_output "bars dashed [None, 720]"
}
