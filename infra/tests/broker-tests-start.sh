#!/usr/bin/env bash
# The start-up part of the broker tests in test-broker.sh, sourced by it after
# broker-helpers.sh: the broker refuses to start on placeholder, short, or $
# passwords and on missing certificates, a real .env in the shell never
# reaches the test broker, and the broker starts without warnings.
#
# Defines test_ functions only; test-broker.sh starts the test broker and runs
# them in name order, whichever file defines them.

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# $status and $ran are set here and read by the helpers, and $OUT, $CERTS,
# $ENV_FILE, and $TEST_ROOT are set elsewhere (SC2034: "appears unused",
# SC2154: "referenced but not assigned").
# shellcheck disable=SC2329,SC2034,SC2154

# Starts the broker once as a second, throwaway project, so the running test
# broker is not touched, with the given env file and certificate folder. Its
# exit code goes in $status and its output in the file $OUT. A broker that
# should have been refused but is still running after 30 s is stopped and
# counts as exit 0, so the test fails rather than hangs.
start_bad_broker() {
  local pid waited=0
  compose_as heimdall-test-bad "$1" "$2" run --rm mosquitto > "$OUT" 2>&1 &
  pid=$!
  while kill -0 "$pid" 2> /dev/null && [ "$waited" -lt 30 ]; do
    sleep 1
    waited=$((waited + 1))
  done
  if kill -0 "$pid" 2> /dev/null; then
    status=0
    docker ps -q --filter label=com.docker.compose.project=heimdall-test-bad | xargs docker rm -f > /dev/null 2>&1
  else
    wait "$pid"
    status=$?
  fi
  wait "$pid" 2> /dev/null
  compose_as heimdall-test-bad "$1" "$2" down -v > /dev/null 2>&1
}

# The .env.example placeholder is never accepted as a password.
test_placeholder_password_stops_the_broker_at_start() {
  local bad_env="$TEST_ROOT/bad.env"
  write_env_file change-me "$bad_env"
  ran="start with MQTT_PASSWORD=change-me"
  start_bad_broker "$bad_env" "$CERTS"
  assert_failed
  assert_output_has "MQTT_PASSWORD"
}

# A password shorter than 8 characters is refused, the same floor InfluxDB and
# Grafana keep, so no broker login is weaker than theirs.
test_short_password_stops_the_broker_at_start() {
  local bad_env="$TEST_ROOT/short.env"
  write_env_file abc1234 "$bad_env"
  ran="start with a 7-character MQTT_PASSWORD"
  start_bad_broker "$bad_env" "$CERTS"
  assert_failed
  assert_output_has "MQTT_PASSWORD is shorter than 8 characters"
}

# A password with a $ is refused. Compose reads $ in .env as the start of a
# variable and the server does not, so the two would disagree on the password;
# $$ in .env is how a $ reaches the broker at all.
test_password_with_a_dollar_sign_stops_the_broker_at_start() {
  local bad_env="$TEST_ROOT/dollar.env"
  # A literal $$, for Compose to turn into one $ (SC2016: no expansion meant).
  # shellcheck disable=SC2016
  write_env_file 'abc$$def' "$bad_env"
  ran="start with a \$ in MQTT_PASSWORD"
  start_bad_broker "$bad_env" "$CERTS"
  assert_failed
  assert_output_has "MQTT_PASSWORD"
}

# Real passwords but an empty certificate folder, as when make-certs.sh was
# skipped, stops the broker with a message saying what to run.
test_missing_certificates_stop_the_broker_at_start() {
  mkdir -p "$TEST_ROOT/empty/certs"
  ran="start with no certificates"
  start_bad_broker "$ENV_FILE" "$TEST_ROOT/empty/certs"
  assert_failed
  assert_output_has "make-certs.sh"
}

# Variables exported in the shell, such as a real .env loaded with set -a,
# never reach the test broker: Compose lets them override --env-file.
test_shell_variables_do_not_reach_the_test_broker() {
  export MQTT_PORT=8883 MQTT_PASSWORD=change-me
  ran="compose config"
  compose config > "$OUT" 2>&1
  status=$?
  assert_status 0
  assert_output_has 'published: "18883"'
  if grep -qF change-me "$OUT"; then
    echo "  the shell's MQTT_PASSWORD reached the test broker's settings"
    exit 1
  fi
}

# The broker starts without warnings. Mosquitto 2.1 warns that future versions
# will refuse to load a file, such as acl, that other users can read.
test_broker_starts_without_warnings() {
  ran="broker log"
  compose logs mosquitto | grep -i "warning" > "$OUT"
  if [ -s "$OUT" ]; then
    echo "  the broker logged warnings:"
    sed 's/^/    /' "$OUT"
    exit 1
  fi
}
