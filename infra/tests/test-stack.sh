#!/usr/bin/env bash
# Tests for InfluxDB and Grafana in infra/docker-compose.yml, next to the
# broker: one docker compose up starts all three; Grafana refuses anonymous
# visitors, the default login, sign-up, and placeholder passwords; InfluxDB
# refuses a short password; Grafana and InfluxDB answer on 127.0.0.1 only;
# InfluxDB refuses requests without a token; Grafana's own InfluxDB login can
# read but not write; the server's token can read and write the bucket and
# nothing else; the bucket keeps 30 days; and data, logins, and the data
# source survive docker compose down and up.
#
# Starts its own stack as the compose project heimdall-stack-test, with fresh
# certificates and random passwords in a scratch folder, so it never touches
# a real stack, .env, or infra/certs. Needs Docker running.
# Run from the repo root: bash infra/tests/test-stack.sh

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# shellcheck disable=SC2329

# shellcheck source-path=SCRIPTDIR source=helpers.sh
source "$(dirname "$0")/helpers.sh" || exit 1
# The broker harness makes the certificates and runs docker compose with them
# and a scratch env file; this file only changes the project name and ports.
# shellcheck source-path=SCRIPTDIR source=broker-helpers.sh
source "$(dirname "$0")/broker-helpers.sh" || exit 1

PROJECT=heimdall-stack-test
NETWORK="${PROJECT}_default"

# Host ports other than the real ones (8883, 8086, 3000) and the broker
# tests' 18883, so a real stack or a broker test run can keep running.
GRAFANA_PORT=13000
INFLUXDB_PORT=18086
GRAFANA="http://127.0.0.1:$GRAFANA_PORT"
INFLUXDB="http://127.0.0.1:$INFLUXDB_PORT"

# Random passwords for this run only, never written outside the scratch folder.
GRAFANA_ADMIN_PW=$(openssl rand -hex 16)
GRAFANA_INFLUXDB_PW=$(openssl rand -hex 16)
INFLUXDB_ADMIN_PW=$(openssl rand -hex 16)

# A test dashboard stands in for dashboard/, which holds no dashboards until
# HMDL-34, so the test can show Grafana loads dashboards from files.
DASHBOARDS="$TEST_ROOT/dashboards"
STACK_OVERRIDE="$TEST_ROOT/stack-override.yml"

# Writes the env file for a stack with the given Grafana admin password and
# InfluxDB admin password, to the given path.
write_stack_env_file() {
  {
    printf '%s=%s\n' MQTT_PORT 18884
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

# Runs docker compose for the test stack, with the test dashboards mounted in
# place of dashboard/.
stack() {
  compose -f "$STACK_OVERRIDE" "$@"
}

# Runs one InfluxDB command-line client command inside the test stack's
# InfluxDB, as its admin, and writes its output to the file $OUT.
influx_cli() {
  ran="influx $1"
  stack exec -T influxdb influx "$@" > "$OUT" 2>&1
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

# Prints this machine's address on its network, or nothing when it has none.
network_address() {
  if command -v ipconfig > /dev/null 2>&1; then
    ipconfig getifaddr en0 2> /dev/null || ipconfig getifaddr en1 2> /dev/null
  else
    hostname -I 2> /dev/null | awk '{ print $1 }'
  fi
}

# Fails the test unless the given service's container port is published on
# 127.0.0.1 only, at the given host port, and the machine's network address,
# when it has one, gets no answer on that port.
assert_loopback_only() {
  local service=$1 container_port=$2 host_port=$3 address
  ran="docker compose port $service $container_port"
  stack port "$service" "$container_port" > "$OUT" 2>&1
  assert_output "127.0.0.1:$host_port"
  address=$(network_address)
  if [ -n "$address" ] && curl -s -m 3 -o /dev/null "http://$address:$host_port/"; then
    echo "  $service answered on this machine's network address $address:$host_port"
    exit 1
  fi
}

# ---- One docker compose up starts the whole stack ----

# Mosquitto, InfluxDB, and Grafana are all running.
test_all_three_services_run() {
  ran="docker compose ps"
  stack ps --status running --services | sort > "$OUT"
  assert_output grafana influxdb mosquitto
}

# ---- Grafana's logins ----

# A visitor who is not logged in gets nothing.
test_grafana_refuses_anonymous_visitors() {
  grafana_get /api/search
  assert_status 401
}

# Grafana's default login, admin with password admin, is refused.
test_grafana_refuses_the_default_login() {
  grafana_get /api/user -u admin:admin
  assert_status 401
}

# Nobody can make their own account. step2 is the request that makes it:
# with sign-up on it answers 200 and the account exists (signup/start answers
# 401 either way, so it would prove nothing). The visitor's password is no
# secret, since the account must never exist, so it is the placeholder.
test_grafana_refuses_sign_up() {
  ran="POST /api/user/signup/step2"
  status=$(curl -s -o "$OUT" -w '%{http_code}' -H 'Content-Type: application/json' \
    -d '{"email":"visitor@example.com","username":"visitor","password":"change-me"}' \
    "$GRAFANA/api/user/signup/step2")
  assert_status 401
  assert_output_has "User signup is disabled"
}

# The admin password from .env logs in, so the refusals above come from a
# working Grafana, not a dead one.
test_grafana_accepts_the_admin_password_from_env() {
  grafana_get /api/user -u "admin:$GRAFANA_ADMIN_PW"
  assert_status 200
  assert_output_has '"login":"admin"'
}

# Grafana answers on this machine's loopback only, never on its network.
test_grafana_listens_on_loopback_only() {
  assert_loopback_only grafana 3000 "$GRAFANA_PORT"
}

# ---- InfluxDB ----

# InfluxDB answers on this machine's loopback only, never on its network.
test_influxdb_listens_on_loopback_only() {
  assert_loopback_only influxdb 8086 "$INFLUXDB_PORT"
}

# InfluxDB refuses a request that carries no token or login, on both its
# v2 API and its v1 query API.
test_influxdb_refuses_requests_without_a_token() {
  ran="GET /api/v2/buckets with no token"
  status=$(curl -s -o "$OUT" -w '%{http_code}' "$INFLUXDB/api/v2/buckets")
  assert_status 401
  ran="v1 query with no login"
  status=$(curl -s -o "$OUT" -w '%{http_code}' --data-urlencode 'q=SHOW DATABASES' "$INFLUXDB/query")
  assert_status 401
}

# The bucket keeps 30 days of data (docs/data-schema.md).
test_bucket_keeps_30_days() {
  influx_cli bucket list -n heimdall --hide-headers
  assert_status 0
  assert_output_has "720h0m0s"
}

# Grafana's InfluxDB login, grafana, can read the bucket but not write to it.
test_grafana_influxdb_login_is_read_only() {
  ran="v1 query as grafana"
  status=$(curl -s -o "$OUT" -w '%{http_code}' -u "grafana:$GRAFANA_INFLUXDB_PW" \
    --data-urlencode 'q=SHOW MEASUREMENTS' "$INFLUXDB/query?db=heimdall")
  assert_status 200
  ran="v1 write as grafana"
  status=$(curl -s -o "$OUT" -w '%{http_code}' -u "grafana:$GRAFANA_INFLUXDB_PW" \
    --data-binary 'node_reading,node=forged p_hpa=1' "$INFLUXDB/write?db=heimdall")
  assert_status 403
}

# The server's token from infra/README.md step 4 can write a reading and read
# it back, as the server does at start to find the last accepted (boot, seq),
# and can do nothing else: it sees no other token and cannot write to any
# other bucket. The token is kept out of $OUT, so a failure never prints it.
test_server_token_reads_and_writes_only_the_bucket() {
  local token
  ran="sh /server-token.sh"
  token=$(stack exec -T influxdb sh /server-token.sh 2> "$OUT" < /dev/null)
  status=$?
  assert_status 0
  ran="write with the server's token"
  status=$(curl -s -o "$OUT" -w '%{http_code}' -H "Authorization: Token $token" \
    --data-binary 'node_reading,node=node-01 p_hpa=1012.345' "$INFLUXDB/api/v2/write?org=heimdall&bucket=heimdall")
  assert_status 204
  ran="read with the server's token"
  status=$(curl -s -o "$OUT" -w '%{http_code}' -H "Authorization: Token $token" \
    -H 'Content-Type: application/vnd.flux' -H 'Accept: application/csv' \
    --data-binary 'from(bucket: "heimdall") |> range(start: -1h) |> filter(fn: (r) => r._measurement == "node_reading")' \
    "$INFLUXDB/api/v2/query?org=heimdall")
  assert_status 200
  assert_output_has "1012.345"
  ran="list tokens with the server's token"
  status=$(curl -s -o "$OUT" -w '%{http_code}' -H "Authorization: Token $token" "$INFLUXDB/api/v2/authorizations")
  assert_status 200
  assert_output_has '"authorizations": []'
  ran="write to another bucket with the server's token"
  status=$(curl -s -o "$OUT" -w '%{http_code}' -H "Authorization: Token $token" \
    --data-binary 'node_reading,node=node-01 p_hpa=1' "$INFLUXDB/api/v2/write?org=heimdall&bucket=_monitoring")
  assert_status 403
}

# ---- Grafana reads InfluxDB with no clicking ----

# The provisioned data source reaches InfluxDB and reads a reading back.
test_data_source_reads_a_reading() {
  influx_cli write -b heimdall 'node_reading,node=node-01 p_hpa=1011.5'
  assert_status 0
  ran="query through Grafana's data source"
  status=$(curl -s -o "$OUT" -w '%{http_code}' -u "admin:$GRAFANA_ADMIN_PW" \
    -H 'Content-Type: application/json' "$GRAFANA/api/ds/query" -d '{
      "from": "now-1h", "to": "now",
      "queries": [{"refId": "A", "datasource": {"uid": "heimdall-influxdb"},
        "rawQuery": true, "resultFormat": "time_series",
        "query": "SELECT last(\"p_hpa\") FROM \"node_reading\""}]}')
  assert_status 200
  assert_output_has "1011.5"
}

# A dashboard saved as a file is loaded into Grafana at start.
test_dashboards_load_from_files() {
  grafana_get /api/dashboards/uid/stack-test -u "admin:$GRAFANA_ADMIN_PW"
  assert_status 200
  assert_output_has '"title":"Stack test"'
}

# ---- Restarts ----

# docker compose down and up keeps the readings, the admin login, and a
# working data source.
test_data_and_logins_survive_down_and_up() {
  influx_cli write -b heimdall 'node_reading,node=node-01 p_hpa=1022.25'
  assert_status 0
  ran="docker compose down, then up"
  stack down > "$OUT" 2>&1 && stack up -d --wait --wait-timeout 180 >> "$OUT" 2>&1
  status=$?
  assert_status 0
  influx_cli query 'from(bucket: "heimdall") |> range(start: -1h) |> filter(fn: (r) => r._field == "p_hpa")'
  assert_status 0
  assert_output_has "1022.25"
  grafana_get /api/datasources/uid/heimdall-influxdb/health -u "admin:$GRAFANA_ADMIN_PW"
  assert_status 200
  assert_output_has '"status":"OK"'
}

# ---- Placeholder passwords ----

# Starts one service once as a throwaway project with the given env file, and
# puts its exit code in $status and its output in the file $OUT.
start_bad_service() {
  compose_as heimdall-stack-test-bad "$2" "$CERTS" run --rm --no-deps "$1" > "$OUT" 2>&1
  status=$?
  compose_as heimdall-stack-test-bad "$2" "$CERTS" down -v > /dev/null 2>&1
}

# The .env.example placeholder is never accepted as Grafana's admin password.
test_placeholder_grafana_password_stops_grafana() {
  local bad_env="$TEST_ROOT/bad-grafana.env"
  write_stack_env_file change-me "$INFLUXDB_ADMIN_PW" "$bad_env"
  ran="start Grafana with GRAFANA_ADMIN_PASSWORD=change-me"
  start_bad_service grafana "$bad_env"
  assert_failed
  assert_output_has "GRAFANA_ADMIN_PASSWORD"
}

# The .env.example placeholder is never accepted as InfluxDB's admin password.
test_placeholder_influxdb_password_stops_influxdb() {
  local bad_env="$TEST_ROOT/bad-influxdb.env"
  write_stack_env_file "$GRAFANA_ADMIN_PW" change-me "$bad_env"
  ran="start InfluxDB with INFLUXDB_ADMIN_PASSWORD=change-me"
  start_bad_service influxdb "$bad_env"
  assert_failed
  assert_output_has "INFLUXDB_ADMIN_PASSWORD"
}

# A password shorter than 8 characters, which InfluxDB's setup would refuse
# with a less clear message, stops InfluxDB at the start check, naming the key.
test_short_influxdb_password_stops_influxdb() {
  local bad_env="$TEST_ROOT/short-influxdb.env"
  write_stack_env_file "$GRAFANA_ADMIN_PW" abc1234 "$bad_env"
  ran="start InfluxDB with a 7-character INFLUXDB_ADMIN_PASSWORD"
  start_bad_service influxdb "$bad_env"
  assert_failed
  assert_output_has "INFLUXDB_ADMIN_PASSWORD is empty or shorter than 8 characters"
}

# Makes the test certificates, the env file, and the test dashboard, then
# starts the whole test stack and waits until every service is ready. The
# stack is removed, with its data, however the run ends.
start_test_stack() {
  trap 'stack down -v > /dev/null 2>&1; rm -rf "$TEST_ROOT"' EXIT
  mkdir -p "$TEST_ROOT/make-certs" "$DASHBOARDS"
  cp "$INFRA_DIR/make-certs.sh" "$TEST_ROOT/make-certs/"
  if ! bash "$TEST_ROOT/make-certs/make-certs.sh" > /dev/null 2>&1; then
    echo "FAIL test-stack: make-certs.sh failed; run bash infra/tests/test-make-certs.sh"
    exit 1
  fi
  write_stack_env_file "$GRAFANA_ADMIN_PW" "$INFLUXDB_ADMIN_PW" "$ENV_FILE"
  printf '{"uid": "stack-test", "title": "Stack test", "panels": [], "schemaVersion": 39}\n' \
    > "$DASHBOARDS/stack-test.json"
  printf 'services:\n  grafana:\n    volumes:\n      - "%s:/etc/grafana/dashboards:ro"\n' \
    "$DASHBOARDS" > "$STACK_OVERRIDE"
  if ! stack up -d --wait --wait-timeout 180 > "$TEST_ROOT/up.out" 2>&1; then
    echo "FAIL test-stack: docker compose up failed:"
    sed 's/^/  /' "$TEST_ROOT/up.out"
    stack logs influxdb grafana 2>&1 | tail -30 | sed 's/^/  /'
    exit 1
  fi
}

start_test_stack
run_all_tests
