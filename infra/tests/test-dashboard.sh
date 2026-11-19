#!/usr/bin/env bash
# Tests for the dashboard in dashboard/, in the stack from
# infra/docker-compose.yml: it loads with no clicking, its live panels follow
# the readings and blank when they stop, its history never joins a gap,
# uncorrected drone heights stand out, and the ceiling alert follows the
# server's call.
#
# Starts its own stack as the compose project heimdall-dashboard-test, with
# fresh certificates and random passwords in a scratch folder, so it never
# touches a real stack, .env, or infra/certs. Needs Docker running.
# Run from the repo root: bash infra/tests/test-dashboard.sh

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# shellcheck disable=SC2329

# shellcheck source-path=SCRIPTDIR source=helpers.sh
source "$(dirname "$0")/helpers.sh" || exit 1
# shellcheck source-path=SCRIPTDIR source=broker-helpers.sh
source "$(dirname "$0")/broker-helpers.sh" || exit 1

# A project and host ports of its own, apart from the real stack's and every
# other test file's, so any of them can run at the same time.
PROJECT=heimdall-dashboard-test
NETWORK="${PROJECT}_default"
MQTT_TEST_PORT=18885
GRAFANA_PORT=13001
INFLUXDB_PORT=18087

# shellcheck source-path=SCRIPTDIR source=stack-helpers.sh
source "$(dirname "$0")/stack-helpers.sh" || exit 1

# The dashboard Grafana loads from dashboard/, read by the tests below for its
# panels' queries and settings, so they test the file that ships.
DASHBOARD_FILE="$INFRA_DIR/../dashboard/heimdall.json"

# Fails the test if the file $OUT, the last run's output, contains the given text.
assert_output_lacks() {
  if grep -qF -- "$1" "$OUT"; then
    echo "  $ran: output has \"$1\", expected it gone"
    exit 1
  fi
}

# Writes one line of InfluxDB line protocol into the test bucket and fails the
# test if InfluxDB refuses it. A line with no time is stamped now by InfluxDB,
# to the nanosecond, after anything an earlier test wrote.
write_now() {
  influx_cli write -b heimdall "$@"
  assert_status 0
}

# Runs every query of the dashboard panel with the given title through
# Grafana, as the dashboard would, and writes the HTTP status to $status and
# the result to the file $OUT.
query_panel() {
  local body
  ran="the \"$1\" panel's queries"
  # The request Grafana's /api/ds/query takes: the panel's own targets.
  body=$(python3 - "$DASHBOARD_FILE" "$1" <<'EOF'
import json, sys
dashboard, title = json.load(open(sys.argv[1])), sys.argv[2]
panel = next(p for p in dashboard["panels"] if p["title"] == title)
queries = [dict(t, intervalMs=1000, maxDataPoints=1000) for t in panel["targets"]]
print(json.dumps({"from": "now-1h", "to": "now", "queries": queries}))
EOF
  )
  status=$(curl -s -o "$OUT" -w '%{http_code}' -u "admin:$GRAFANA_ADMIN_PW" \
    -H 'Content-Type: application/json' -d "$body" "$GRAFANA/api/ds/query")
}

# Writes the ceiling alert's state (inactive, pending, or firing) to the file $OUT.
ceiling_alert_state() {
  ran="the ceiling alert's state"
  curl -s -u "admin:$GRAFANA_ADMIN_PW" "$GRAFANA/api/prometheus/grafana/api/v1/rules" \
    | python3 -c 'import json, sys
rules = [r for g in json.load(sys.stdin)["data"]["groups"] for r in g["rules"]]
print(next(r["state"] for r in rules if r["name"] == "Drone near the ceiling"))' > "$OUT" 2>&1
}

# Fails the test unless the ceiling alert is in the given state within the
# given number of seconds.
assert_ceiling_alert_within() {
  local tries
  for tries in $(seq "$2"); do
    ceiling_alert_state
    if [ "$(cat "$OUT")" = "$1" ]; then return; fi
    sleep 1
  done
  assert_output "$1"
}

# The dashboard in dashboard/ is in Grafana at start, with no clicking.
test_dashboard_loads_from_its_file() {
  grafana_get /api/dashboards/uid/heimdall -u "admin:$GRAFANA_ADMIN_PW"
  assert_status 200
  assert_output_has '"title":"Heimdall"'
}

# The live pressure shows a new reading, then blanks once readings stop for
# 15 s, when the server calls the node stale (docs/data-schema.md).
test_live_pressure_shows_a_reading_then_blanks_when_readings_stop() {
  write_now 'node_reading,node=node-01 p_hpa=1009.876'
  query_panel "Reference pressure"
  assert_status 200
  assert_output_has "1009.876"
  sleep 16
  query_panel "Reference pressure"
  assert_status 200
  assert_output_lacks "1009.876"
}

# The state panel has a label and color for every state the server sets, and
# shows the newest one.
test_node_state_panel_shows_every_server_state() {
  ran="the \"Node state\" panel's value mappings"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panel = next(p for p in json.load(open(sys.argv[1]))["panels"] if p["title"] == "Node state")
print(" ".join(sorted(panel["fieldConfig"]["defaults"]["mappings"][0]["options"])))
EOF
  assert_output "ok rejecting stale tamper unarmed"
  write_now 'node_state,node=node-01 state="tamper",age_s=1i'
  query_panel "Node state"
  assert_status 200
  assert_output_has '"tamper"'
}

# If the server stops, the state panel never keeps showing its last state:
# it shows "No state" once the newest state is 15 s old.
test_node_state_blanks_when_the_server_stops() {
  write_now 'node_state,node=node-01 state="ok",age_s=1i'
  query_panel "Node state"
  assert_status 200
  assert_output_has '"ok"'
  sleep 16
  query_panel "Node state"
  assert_status 200
  assert_output_lacks '"ok"'
  assert_output_lacks '"tamper"'
}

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

# The ceiling alert follows the server's call, ceiling_alert, and never a
# margin of its own: a drone 0.2 m under the ceiling that the server has not
# flagged stays quiet, and the alert fires within one check (10 s) of the
# server flagging it. It first waits out any flag an earlier test left.
test_ceiling_alert_follows_the_servers_call() {
  assert_ceiling_alert_within inactive 40
  write_now 'drone_altitude,drone=tello-01 alt_m=2.8,corrected=true,ceiling_margin_m=0.2,ceiling_alert=false'
  sleep 12
  ceiling_alert_state
  assert_output "inactive"
  write_now 'drone_altitude,drone=tello-01 alt_m=2.8,corrected=true,ceiling_margin_m=0.2,ceiling_alert=true'
  assert_ceiling_alert_within firing 30
}

# A single flagged drone state that reaches InfluxDB 4 s after it was taken,
# so it may land just after the check that should have seen it, still fires
# the alert: each check looks back further than the 10 s between checks. It
# first waits out any flag an earlier test left.
test_a_single_late_flag_still_fires_the_ceiling_alert() {
  local taken
  assert_ceiling_alert_within inactive 40
  taken=$(( $(date +%s) - 4 ))
  write_now --precision s \
    "drone_altitude,drone=tello-01 alt_m=2.9,corrected=true,ceiling_margin_m=0.1,ceiling_alert=true $taken"
  assert_ceiling_alert_within firing 15
}

# The altitude panel's "Not corrected" line holds exactly the heights the
# server could not correct with the node's reference, so they never pass for
# corrected ones.
test_altitude_panel_marks_uncorrected_heights() {
  write_now 'drone_altitude,drone=tello-01 alt_m=1.234,corrected=false,ceiling_margin_m=1.766,ceiling_alert=false'
  write_now 'drone_altitude,drone=tello-01 alt_m=2.345,corrected=true,ceiling_margin_m=0.655,ceiling_alert=false'
  query_panel "Drone altitude vs ceiling"
  assert_status 200
  ran="the \"Not corrected\" line's heights"
  python3 -c 'import json, sys
frames = json.load(open(sys.argv[1]))["results"]["C"]["frames"]
print(" ".join(str(v) for f in frames for v in f["data"]["values"][1]))' "$OUT" > "$OUT.values" 2>&1
  mv "$OUT.values" "$OUT"
  assert_output_has "1.234"
  assert_output_lacks "2.345"
}

# The altitude axis starts at 0 but never hides a height below it, such as
# the barometer's dip at touchdown, so the panel shows what the server stored.
test_altitude_axis_shows_heights_below_zero() {
  ran="the \"Drone altitude vs ceiling\" panel's axis"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panel = next(p for p in json.load(open(sys.argv[1]))["panels"] if p["title"] == "Drone altitude vs ceiling")
defaults = panel["fieldConfig"]["defaults"]
print(f"min={defaults.get('min')} softMin={defaults['custom'].get('axisSoftMin')}")
EOF
  assert_output "min=None softMin=0"
}

# Grafana ties the ceiling alert to the dashboard's altitude panel, so its
# state shows there.
test_ceiling_alert_shows_on_the_altitude_panel() {
  ran="the ceiling alert's dashboard link"
  curl -s -u "admin:$GRAFANA_ADMIN_PW" "$GRAFANA/api/v1/provisioning/alert-rules/heimdall-ceiling" \
    | python3 -c 'import json, sys
dashboard = json.load(open(sys.argv[1]))
panel = next(p for p in dashboard["panels"] if p["title"] == "Drone altitude vs ceiling")
rule = json.load(sys.stdin)
links = (rule["annotations"]["__dashboardUid__"], rule["annotations"]["__panelId__"])
print("linked" if links == (dashboard["uid"], str(panel["id"])) else f"linked to {links}")' \
      "$DASHBOARD_FILE" > "$OUT" 2>&1
  assert_output "linked"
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

start_test_stack test-dashboard
run_all_tests
