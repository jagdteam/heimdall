#!/usr/bin/env bash
# Shared harness for test-stack.sh and test-dashboard.sh, sourced after
# helpers.sh and broker-helpers.sh: starts the whole stack from
# infra/docker-compose.yml (broker, InfluxDB, and Grafana) with fresh
# certificates and random passwords in the scratch folder, and talks to
# InfluxDB and Grafana. It never touches a real stack, .env, or infra/certs.
#
# The file that sources this one first sets PROJECT, NETWORK, MQTT_TEST_PORT,
# GRAFANA_PORT, and INFLUXDB_PORT, its own so two test files can run at once.

# The test files that source this one use these names and set $status and
# $ran, which shellcheck cannot see when it checks this file alone (SC2034:
# "appears unused", SC2154: "referenced but not assigned").
# shellcheck disable=SC2034,SC2154

GRAFANA="http://127.0.0.1:$GRAFANA_PORT"
INFLUXDB="http://127.0.0.1:$INFLUXDB_PORT"

# Random passwords for this run only, never written outside the scratch folder.
GRAFANA_ADMIN_PW=$(openssl rand -hex 16)
GRAFANA_INFLUXDB_PW=$(openssl rand -hex 16)
INFLUXDB_ADMIN_PW=$(openssl rand -hex 16)

# Writes the env file for a stack with the given Grafana admin password and
# InfluxDB admin password, to the given path.
write_stack_env_file() {
  {
    printf '%s=%s\n' MQTT_PORT "$MQTT_TEST_PORT"
    printf '%s=%s\n' MQTT_PASSWORD "$SERVER_PW"
    printf '%s=%s\n' MQTT_NODE_01_PASSWORD "$NODE_PW"
    printf '%s=%s\n' INFLUXDB_PORT "$INFLUXDB_PORT"
    printf '%s=%s\n' INFLUXDB_ORG heimdall
    printf '%s=%s\n' INFLUXDB_BUCKET heimdall
    printf '%s=%s\n' INFLUXDB_ADMIN_PASSWORD "$2"
    printf '%s=%s\n' GRAFANA_PORT "$GRAFANA_PORT"
    printf '%s=%s\n' GRAFANA_ADMIN_PASSWORD "$1"
    printf '%s=%s\n' GRAFANA_INFLUXDB_PASSWORD "$GRAFANA_INFLUXDB_PW"
  } > "$3"
}

# Runs one InfluxDB command-line client command inside the test stack's
# InfluxDB, as its admin, and writes its output to the file $OUT.
influx_cli() {
  ran="influx $1"
  compose exec -T influxdb influx "$@" > "$OUT" 2>&1
  status=$?
}

# Requests the given Grafana API path with any extra curl options and writes
# the HTTP status to $status and the body to the file $OUT.
grafana_get() {
  local path=$1
  shift
  ran="GET $path"
  status=$(curl -s -o "$OUT" -w '%{http_code}' "$@" "$GRAFANA$path")
}

# Makes the test certificates and the env file, then starts the whole test
# stack and waits until every service is ready, Grafana included. The stack is removed, with
# its data, however the run ends. The given name labels any failure.
start_test_stack() {
  local name=$1
  trap 'compose down -v > /dev/null 2>&1; rm -rf "$TEST_ROOT"' EXIT
  mkdir -p "$TEST_ROOT/make-certs"
  cp "$INFRA_DIR/make-certs.sh" "$TEST_ROOT/make-certs/"
  if ! bash "$TEST_ROOT/make-certs/make-certs.sh" > /dev/null 2>&1; then
    echo "FAIL $name: make-certs.sh failed; run bash infra/tests/test-make-certs.sh"
    exit 1
  fi
  write_stack_env_file "$GRAFANA_ADMIN_PW" "$INFLUXDB_ADMIN_PW" "$ENV_FILE"
  if ! compose up -d --wait --wait-timeout 180 > "$TEST_ROOT/up.out" 2>&1; then
    echo "FAIL $name: docker compose up failed:"
    sed 's/^/  /' "$TEST_ROOT/up.out"
    compose logs influxdb grafana 2>&1 | tail -30 | sed 's/^/  /'
    exit 1
  fi
  wait_for_grafana "$name"
}

# Waits until Grafana has loaded what it provisions: its health check passes
# as soon as its web server is up, while the admin login, the data source and
# the dashboard can take seconds more, and a query sent then fails with 401,
# 404 or 500. Gives up after 60 s. The given name labels any failure.
wait_for_grafana() {
  local body query dashboard
  body='{"from": "now-1h", "to": "now", "queries": [{"refId": "A",
    "datasource": {"type": "influxdb", "uid": "heimdall-influxdb"}, "rawQuery": true,
    "resultFormat": "table", "query": "SHOW MEASUREMENTS"}]}'
  for _ in $(seq 1 120); do
    query=$(curl -s -o /dev/null -w '%{http_code}' -u "admin:$GRAFANA_ADMIN_PW" \
      -H 'Content-Type: application/json' -d "$body" "$GRAFANA/api/ds/query")
    dashboard=$(curl -s -o /dev/null -w '%{http_code}' -u "admin:$GRAFANA_ADMIN_PW" \
      "$GRAFANA/api/dashboards/uid/heimdall")
    if [ "$query" = 200 ] && [ "$dashboard" = 200 ]; then
      return 0
    fi
    sleep 0.5
  done
  echo "FAIL $1: Grafana did not load its data source and dashboard within 60 s" \
    "(last query $query, dashboard $dashboard)"
  compose logs grafana 2>&1 | tail -30 | sed 's/^/  /'
  exit 1
}
