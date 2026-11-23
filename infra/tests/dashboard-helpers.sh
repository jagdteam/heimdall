#!/usr/bin/env bash
# Shared helpers for test-dashboard.sh, sourced by it after helpers.sh,
# broker-helpers.sh, and stack-helpers.sh and before the dashboard-tests-*.sh
# files: the dashboard file under test, the queries that run a panel or an
# annotation through Grafana, and the assertions on their output.

# The test files use these names and set $status and $ran, which shellcheck
# cannot see when it checks this file alone (SC2034: "appears unused", SC2154:
# "referenced but not assigned").
# shellcheck disable=SC2034,SC2154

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
