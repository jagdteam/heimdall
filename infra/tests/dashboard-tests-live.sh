#!/usr/bin/env bash
# The live section of the dashboard tests in test-dashboard.sh, sourced by it
# after dashboard-helpers.sh: the dashboard loads, the live pressure and state
# panels follow the readings and blank when they stop, the system diagram,
# the last reading age, and the layout of the sections.
#
# Defines test_ functions only; test-dashboard.sh starts the stack and runs
# them in name order, whichever file defines them.

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# $status and $ran are set here and read by the helpers, and $OUT and
# $DASHBOARD_FILE are set elsewhere (SC2034: "appears unused", SC2154:
# "referenced but not assigned").
# shellcheck disable=SC2329,SC2034,SC2154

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

# No label on the system diagram touches another or leaves its box: every
# title, subtitle, and value has a band of its own, inside its box, so a
# narrow window that wraps a label cannot run it into the next.
test_system_canvas_labels_never_overlap() {
  ran="the \"System\" canvas's label bands"
  python3 - "$DASHBOARD_FILE" > "$OUT" 2>&1 <<'EOF'
import json, sys
panel = next(p for p in json.load(open(sys.argv[1]))["panels"] if p["title"] == "System")
elements = panel["options"]["root"]["elements"]
def area(e):
    p = e["placement"]
    return p["left"], 100 - p["right"], p["top"], 100 - p["bottom"]
boxes = {e["name"]: area(e) for e in elements if e["type"] == "rectangle"}
labels = [e for e in elements if e["type"] != "rectangle"]
outside, touching = [], []
for e in labels:
    l, r, t, b = area(e)
    bl, br, bt, bb = next(a for n, a in boxes.items() if n.startswith(e["name"].split()[0]))
    if not (bl <= l and r <= br and bt <= t and b <= bb):
        outside.append(e["name"])
for i, a in enumerate(labels):
    for c in labels[i + 1:]:
        (l1, r1, t1, b1), (l2, r2, t2, b2) = area(a), area(c)
        if max(l1, l2) < min(r1, r2) and max(t1, t2) < min(b1, b2):
            touching.append(f"{a['name']} on {c['name']}")
print("labels: " + str(len(labels)))
print("outside their box: " + ", ".join(outside))
print("overlapping: " + ", ".join(touching))
EOF
  assert_output "labels: 17" "outside their box: " "overlapping: "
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
