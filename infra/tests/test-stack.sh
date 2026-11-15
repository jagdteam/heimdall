#!/usr/bin/env bash
# Tests for InfluxDB and Grafana in infra/docker-compose.yml, next to the
# broker: one docker compose up starts all three; Grafana refuses anonymous
# visitors, the default login, sign-up, and placeholder passwords; InfluxDB
# refuses a short password; Grafana and InfluxDB answer on 127.0.0.1 only;
# InfluxDB refuses requests without a token; Grafana's own InfluxDB login can
# read but not write; the server's token can read and write the bucket and
# nothing else; the bucket keeps 30 days; and data, logins, and the data
# source survive docker compose down and up. The dashboard's own tests are in
# test-dashboard.sh.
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

# A project and host ports of its own, apart from the real stack's (8883,
# 8086, 3000) and every other test file's, so any of them can run at the same time.
PROJECT=heimdall-stack-test
NETWORK="${PROJECT}_default"
MQTT_TEST_PORT=18884
GRAFANA_PORT=13000
INFLUXDB_PORT=18086

# shellcheck source-path=SCRIPTDIR source=stack-helpers.sh
source "$(dirname "$0")/stack-helpers.sh" || exit 1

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
  compose port "$service" "$container_port" > "$OUT" 2>&1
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
  compose ps --status running --services | sort > "$OUT"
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
  token=$(compose exec -T influxdb sh /server-token.sh 2> "$OUT" < /dev/null)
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

# ---- Restarts ----

# docker compose down and up keeps the readings, the admin login, and a
# working data source.
test_data_and_logins_survive_down_and_up() {
  influx_cli write -b heimdall 'node_reading,node=node-01 p_hpa=1022.25'
  assert_status 0
  ran="docker compose down, then up"
  compose down > "$OUT" 2>&1 && compose up -d --wait --wait-timeout 180 >> "$OUT" 2>&1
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

start_test_stack test-stack
run_all_tests
