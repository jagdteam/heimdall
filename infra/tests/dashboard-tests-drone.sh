#!/usr/bin/env bash
# The drone and alert part of the dashboard tests in test-dashboard.sh, sourced
# by it after dashboard-helpers.sh: the ceiling alert, the drone altitude,
# heights, and battery panels, and the annotations.
#
# Defines test_ functions only; test-dashboard.sh starts the stack and runs
# them in name order, whichever file defines them. The ceiling flag the
# Ceiling alerts annotation test writes must come after the alert tests.

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# $status and $ran are set here and read by the helpers, and $OUT and
# $DASHBOARD_FILE are set elsewhere (SC2034: "appears unused", SC2154:
# "referenced but not assigned").
# shellcheck disable=SC2329,SC2034,SC2154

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

# A single flagged drone state that reaches InfluxDB 2 s after it was taken,
# so it may land just after the check that should have seen it, still fires
# the alert: each check looks back 5 s further than the 10 s between checks.
# That 5 s is shared by the point's lateness, the second its time is cut to
# (precision s), and a check that runs late, so a lateness near 5 s leaves
# nothing for the last two and a loaded machine fails the test (HMDL-87).
# The 20 s wait is the 10 s between checks plus 10 s for a late one. It first
# waits out any flag an earlier test left.
test_a_single_late_flag_still_fires_the_ceiling_alert() {
  local taken
  assert_ceiling_alert_within inactive 40
  taken=$(( $(date +%s) - 2 ))
  write_now --precision s \
    "drone_altitude,drone=tello-01 alt_m=2.9,corrected=true,ceiling_margin_m=0.1,ceiling_alert=true $taken"
  assert_ceiling_alert_within firing 20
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

# With no drone data the system diagram's Tello box reads "No drone data". A
# metric-value element shows "Field not found" when the query returns nothing,
# so the box is a text element in field mode, which shows its fixed text then
# and the formatted altitude once the field is there.
test_system_canvas_tello_box_says_no_drone_data_when_empty() {
  ran="the \"System\" canvas's Tello box"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panel = next(p for p in json.load(open(sys.argv[1]))["panels"] if p["title"] == "System")
box = next(e for e in panel["options"]["root"]["elements"] if e["name"] == "Drone value")
text = box["config"]["text"]
print(box["type"], text["mode"], text["field"], repr(text["fixed"]))
EOF
  assert_output "text field Altitude 'No drone data'"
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
