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

# Runs the given InfluxQL through Grafana, the way a panel does, and writes the
# HTTP status to $status and the result, under the refId A, to the file $OUT.
query_influxql() {
  local body
  ran="the query $1"
  body=$(python3 - "$1" <<'EOF'
import json, sys
query = {"refId": "A", "datasource": {"type": "influxdb", "uid": "heimdall-influxdb"}, "rawQuery": True,
         "resultFormat": "time_series", "query": sys.argv[1], "intervalMs": 1000, "maxDataPoints": 1000}
print(json.dumps({"from": "now-1h", "to": "now", "queries": [query]}))
EOF
  )
  status=$(curl -s -o "$OUT" -w '%{http_code}' -u "admin:$GRAFANA_ADMIN_PW" \
    -H 'Content-Type: application/json' -d "$body" "$GRAFANA/api/ds/query")
}

# Runs the query of the dashboard annotation with the given name through
# Grafana, as the dashboard does (a raw query under the refId
# metricFindQuery), and writes the HTTP status to $status and the result to
# the file $OUT.
query_annotation() {
  local body
  ran="the \"$1\" annotation's query"
  body=$(python3 - "$DASHBOARD_FILE" "$1" <<'EOF'
import json, sys
dashboard, name = json.load(open(sys.argv[1])), sys.argv[2]
annotation = next(a for a in dashboard["annotations"]["list"] if a["name"] == name)
query = {"refId": "metricFindQuery", "datasource": annotation["datasource"], "rawQuery": True,
         "query": annotation["target"]["query"]}
print(json.dumps({"from": "now-1h", "to": "now", "queries": [query]}))
EOF
  )
  status=$(curl -s -o "$OUT" -w '%{http_code}' -u "admin:$GRAFANA_ADMIN_PW" \
    -H 'Content-Type: application/json' -d "$body" "$GRAFANA/api/ds/query")
}

# Rewrites the file $OUT, a /api/ds/query result, as every value of the query
# with the given refId, one per line, without the times (or with them, when a
# second argument is given).
query_values() {
  python3 -c 'import json, sys
frames = json.load(open(sys.argv[2]))["results"][sys.argv[1]]["frames"]
for frame in frames:
    for field, values in zip(frame["schema"]["fields"], frame["data"]["values"]):
        if field["type"] != "time" or len(sys.argv) > 3:
            for value in values:
                if value is not None:
                    print(value)' "$1" "$OUT" ${2:+with-times} > "$OUT.values" 2>&1
  mv "$OUT.values" "$OUT"
}

# Fails the test unless the file $OUT has the given text as a whole line.
assert_output_line() {
  if ! grep -qxF -- "$1" "$OUT"; then
    echo "  $ran: values were:"
    sed 's/^/    /' "$OUT"
    echo "  expected one to be $1"
    exit 1
  fi
}

# Fails the test unless one line of the file $OUT is the given number, give or
# take a millionth, or the second argument.
assert_output_near() {
  if ! python3 -c 'import sys
want, within = float(sys.argv[1]), float(sys.argv[3])
sys.exit(0 if any(abs(float(line) - want) < within for line in open(sys.argv[2])) else 1)' "$1" "$OUT" "${2:-0.000001}"; then
    echo "  $ran: values were:"
    sed 's/^/    /' "$OUT"
    echo "  expected one to be near $1"
    exit 1
  fi
}

# Writes the number the given InfluxQL returns, such as a count of every
# reading written so far, to $1, so a test can work out what a panel should show.
influxql_number() {
  query_influxql "$2"
  assert_status 200
  query_values A
  printf -v "$1" '%s' "$(sed -n 1p "$OUT")"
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

# The dashboard is in three sections, each opened by a row header, in the
# order a reader needs them, and no two panels cover the same spot.
test_dashboard_is_in_sections_with_no_overlap() {
  ran="the dashboard's layout"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panels = json.load(open(sys.argv[1]))["panels"]
rows = [p for p in panels if p["type"] == "row"]
for i, row in enumerate(rows):
    end = rows[i + 1]["gridPos"]["y"] if i + 1 < len(rows) else 10**6
    inside = [p for p in panels if p["type"] != "row" and row["gridPos"]["y"] < p["gridPos"]["y"] < end]
    inside.sort(key=lambda p: (p["gridPos"]["y"], p["gridPos"]["x"]))
    print(f"{row['title']} (collapsed {row['collapsed']}): " + ", ".join(p["title"] for p in inside))
cells, clashes = {}, set()
for p in panels:
    g = p["gridPos"]
    for x in range(g["x"], g["x"] + g["w"]):
        for y in range(g["y"], g["y"] + g["h"]):
            if (x, y) in cells:
                clashes.add(f"{p['title']} on {cells[(x, y)]}")
            cells[(x, y)] = p["title"]
print("overlaps: " + ", ".join(sorted(clashes)))
EOF
  assert_output \
    "Live now (collapsed False): System, Reference pressure, Node state, Last reading age, Signatures verified" \
    "72 h run (collapsed False): Readings received, Reboots, Rejected messages, Reference pressure history, Reference drift as height error, Data freshness, Temperature history, Tilt history, Uptime, Readings per hour, Readings accepted and rejected, Node state history" \
    "Drone (ungraded demo) (collapsed False): Drone altitude vs ceiling, Drone heights compared, Drone battery" \
    "overlaps: "
}

# The system diagram shows what the node, broker, server, InfluxDB, and drone
# are doing from the newest values: it gets the node's pressure and the
# server's state, every box's color and text comes from a value the queries
# name, and it says the broker and InfluxDB are judged from evidence.
test_system_canvas_shows_the_live_values() {
  write_now 'node_reading,node=node-01 p_hpa=1004.321,seq=7i'
  write_now 'node_state,node=node-01 state="ok",age_s=2i'
  query_panel "System"
  assert_status 200
  assert_output_has "1004.321"
  assert_output_has '"ok"'
  ran="the \"System\" canvas's boxes and values"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panel = next(p for p in json.load(open(sys.argv[1]))["panels"] if p["title"] == "System")
elements = panel["options"]["root"]["elements"]
print("boxes: " + " ".join(e["name"] for e in elements if e["type"] == "rectangle"))
named = {t["alias"] for t in panel["targets"]}
used = {e["config"]["text"]["field"] for e in elements if e["config"]["text"].get("mode") == "field"}
used |= {e["background"]["color"]["field"] for e in elements if "field" in e["background"]["color"]}
print("values not queried: " + ", ".join(sorted(used - named)))
print("says evidence: " + str("evidence" in panel["description"]))
EOF
  assert_output "boxes: Node Broker Server InfluxDB Grafana Drone" "values not queried: " "says evidence: True"
}

# Last reading age shows how old the newest reading was at the server's last
# state write, and goes from green to orange at 15 s and red at 60 s. Its first
# step is a neutral color, so the "No state" shown with no age is not green.
test_last_reading_age_shows_the_age_in_seconds() {
  write_now 'node_state,node=node-01 state="ok",age_s=7i'
  query_panel "Last reading age"
  assert_status 200
  query_values A
  assert_output "7"
  ran="the \"Last reading age\" panel's unit and colors"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panel = next(p for p in json.load(open(sys.argv[1]))["panels"] if p["title"] == "Last reading age")
defaults = panel["fieldConfig"]["defaults"]
print(defaults["unit"], [(s["color"], s["value"]) for s in defaults["thresholds"]["steps"]], defaults["noValue"])
EOF
  assert_output "s [('text', None), ('green', 0), ('orange', 15), ('red', 60)] No state"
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

# The drone panel puts the Tello's barometer, its own height, its downward
# sensor, and the server's corrected height side by side, in meters: the
# Tello's centimeters are divided by 100.
test_drone_heights_compared_has_all_four_series_in_meters() {
  write_now 'drone_state,drone=tello-01 baro_m=4.321,h_cm=250i,tof_cm=237i,bat_pct=55i,motor_s=9i'
  write_now 'drone_altitude,drone=tello-01 alt_m=3.987,corrected=true,ceiling_margin_m=1.0,ceiling_alert=false'
  query_panel "Drone heights compared"
  assert_status 200
  for series in A:4.321:"Tello barometer" B:2.5:"Tello height" C:2.37:"Distance to floor" D:3.987:"Corrected height"; do
    IFS=: read -r ref value name <<< "$series"
    ran="the \"$name\" series"
    python3 -c 'import json, sys
frames = json.load(open(sys.argv[2]))["results"][sys.argv[1]]["frames"]
print(" ".join(f["schema"]["fields"][1]["config"]["displayNameFromDS"] for f in frames))' "$ref" "$OUT" > "$OUT.names" 2>&1
    grep -qF -- "$name" "$OUT.names" || { echo "  $ran: has no series of that name, got: $(cat "$OUT.names")"; exit 1; }
    query_values "$ref"
    assert_output_near "$value"
    query_panel "Drone heights compared"
  done
}

# The battery tile shows the newest charge the drone sent, and turns orange
# under 40 % and red under 20 %. Its first step is a neutral color, so the
# "No drone data" shown with no charge is not a red alarm.
test_drone_battery_shows_the_newest_charge() {
  write_now 'drone_state,drone=tello-01 baro_m=1.0,h_cm=100i,tof_cm=100i,bat_pct=63i,motor_s=3i'
  query_panel "Drone battery"
  assert_status 200
  query_values A
  ran="the \"Drone battery\" panel's newest charge"
  assert_output_near "63"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panel = next(p for p in json.load(open(sys.argv[1]))["panels"] if p["title"] == "Drone battery")
defaults = panel["fieldConfig"]["defaults"]
print([(s["color"], s["value"]) for s in defaults["thresholds"]["steps"]], panel["options"]["graphMode"])
EOF
  assert_output "[('text', None), ('red', 0), ('orange', 20), ('green', 40)] area"
}

# The three annotation queries are valid InfluxQL that Grafana and InfluxDB
# accept, each with a color of its own, and none replaces the built-in
# alert annotations.
test_annotation_queries_are_valid() {
  local name
  for name in "Reboots" "Resets" "Ceiling alerts"; do
    query_annotation "$name"
    assert_status 200
    assert_output_lacks '"error"'
  done
  ran="the dashboard's annotations"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
annotations = json.load(open(sys.argv[1]))["annotations"]["list"]
ours = [a for a in annotations if not a.get("builtIn")]
print(", ".join(a["name"] for a in ours), len({a["iconColor"] for a in ours}) == len(ours))
print("built-in kept: " + str(any(a.get("builtIn") for a in annotations)))
EOF
  assert_output "Reboots, Resets, Ceiling alerts True" "built-in kept: True"
}

# The Reboots annotation marks the 10 s where the boot number went up, and
# none of the time before. Named to run after the Reboots count test, which
# needs a stack with no boot number in it.
test_reboots_marked_where_the_boot_number_goes_up() {
  local taken
  taken=$(( $(date +%s) - 300 ))
  write_now --precision s "node_reading,node=node-01 p_hpa=1010.0,boot=100i,seq=1i $taken"
  write_now --precision s "node_reading,node=node-01 p_hpa=1010.0,boot=101i,seq=2i $(( taken + 20 ))"
  query_annotation "Reboots"
  assert_status 200
  query_values metricFindQuery time
  assert_output_line "$(( (taken + 20) / 10 * 10 * 1000 ))"
  assert_output_line "1"
}

# The Resets annotation marks an operator's reset with its reason.
test_resets_marked_with_their_reason() {
  write_now 'node_reset,node=node-01 reason="flash erase"'
  query_annotation "Resets"
  assert_status 200
  assert_output_has "flash erase"
}

# The Ceiling alerts annotation marks the drone states the server flagged
# inside the margin, with the height. It runs after the alert tests, so the
# flag it writes never reaches them.
test_drone_ceiling_flags_marked_with_the_height() {
  write_now 'drone_altitude,drone=tello-01 alt_m=3.456,corrected=true,ceiling_margin_m=0.1,ceiling_alert=true'
  query_annotation "Ceiling alerts"
  assert_status 200
  assert_output_has "3.456"
}

start_test_stack test-dashboard
run_all_tests
