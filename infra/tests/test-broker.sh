#!/usr/bin/env bash
# Tests for the Mosquitto broker in infra/docker-compose.yml: each login may
# publish and read exactly the topics docs/adr/0005 gives it, the broker
# refuses wrong or missing passwords, plaintext, and placeholder passwords,
# refuses messages over its size limit, readings queued for an offline
# server survive a broker restart, and no login can take another's session.
#
# Starts its own broker as the compose project heimdall-test, with fresh
# certificates and random passwords in a scratch folder, so it never touches
# a real broker, .env, or infra/certs. Needs Docker running.
# Run from the repo root: bash infra/tests/test-broker.sh
#
# Delivery tests use persistent sessions so they never race the broker: a
# client subscribes and leaves (its session stays), messages are published,
# then it reconnects and must receive exactly the allowed ones. A refused
# publish followed by an allowed one shows the refused one was dropped, not late.

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# shellcheck disable=SC2329

# shellcheck source-path=SCRIPTDIR source=helpers.sh
source "$(dirname "$0")/helpers.sh" || exit 1
# shellcheck source-path=SCRIPTDIR source=broker-helpers.sh
source "$(dirname "$0")/broker-helpers.sh" || exit 1

# ---- Delivery between the logins, as docs/adr/0005 lists them ----

# The node's reading reaches the server.
test_node_reading_reaches_the_server() {
  subscribe server srv-reading heimdall/v1/node/+/reading
  publish node-01 heimdall/v1/node/node-01/reading reading-1
  receive server srv-reading 1 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading reading-1"
}

# The server's ack reaches the node it is for.
test_server_ack_reaches_its_node() {
  subscribe node-01 node-ack heimdall/v1/node/node-01/ack
  publish server heimdall/v1/node/node-01/ack ack-1
  receive node-01 node-ack 1 heimdall/v1/node/node-01/ack
  assert_output "heimdall/v1/node/node-01/ack ack-1"
}

# The drone laptop's drone state reaches the server.
test_drone_state_reaches_the_server() {
  subscribe server srv-drone heimdall/v1/drone/+/state
  publish tello-01 heimdall/v1/drone/tello-01/state state-1
  receive server srv-drone 1 heimdall/v1/drone/+/state
  assert_output "heimdall/v1/drone/tello-01/state state-1"
}

# The drone laptop receives the node's readings.
test_drone_laptop_reads_node_readings() {
  subscribe tello-01 tello-readings heimdall/v1/node/+/reading
  publish node-01 heimdall/v1/node/node-01/reading reading-2
  receive tello-01 tello-readings 1 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading reading-2"
}

# ---- What each login must not do ----

# node-01 cannot publish a reading under another node's id.
test_node_cannot_publish_as_another_node() {
  subscribe server srv-other-node heimdall/v1/node/+/reading
  publish node-01 heimdall/v1/node/node-02/reading forged
  publish node-01 heimdall/v1/node/node-01/reading genuine
  receive server srv-other-node 1 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading genuine"
}

# node-01 receives only its own acks.
test_node_cannot_read_another_nodes_acks() {
  subscribe node-01 node-other-ack heimdall/v1/node/node-02/ack heimdall/v1/node/node-01/ack
  publish server heimdall/v1/node/node-02/ack not-yours
  publish server heimdall/v1/node/node-01/ack yours
  receive node-01 node-other-ack 1 heimdall/v1/node/node-02/ack heimdall/v1/node/node-01/ack
  assert_output "heimdall/v1/node/node-01/ack yours"
}

# node-01 cannot publish its own ack; only the server acks. node-01 is the
# only login that reads its acks, and one login has one session, so the
# refusal is shown by the broker's MQTT 5 answer, reason 135 (not authorized),
# then the server's ack is shown still to arrive.
test_node_cannot_ack_itself() {
  ran="publish as node-01 to its own ack topic over MQTT 5"
  client mosquitto_pub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -u node-01 -P "$NODE_PW" -V 5 -q 1 -d -t heimdall/v1/node/node-01/ack -m self-made > "$OUT" 2>&1
  status=$?
  assert_output_has "PUBACK (Mid: 1, RC:135)"
  subscribe node-01 node-self-ack heimdall/v1/node/node-01/ack
  publish server heimdall/v1/node/node-01/ack from-server
  receive node-01 node-self-ack 1 heimdall/v1/node/node-01/ack
  assert_output "heimdall/v1/node/node-01/ack from-server"
}

# The server cannot publish a reading, so it cannot forge one. The drone
# laptop watches, since a login as the server would take over the server's
# own waiting session.
test_server_cannot_publish_readings() {
  subscribe tello-01 tello-forge heimdall/v1/node/+/reading
  publish server heimdall/v1/node/node-01/reading forged
  publish node-01 heimdall/v1/node/node-01/reading genuine
  receive tello-01 tello-forge 1 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading genuine"
}

# The drone laptop cannot publish a reading, so it cannot forge one.
test_drone_laptop_cannot_publish_readings() {
  subscribe server srv-tello-forge heimdall/v1/node/+/reading
  publish tello-01 heimdall/v1/node/node-01/reading forged
  publish node-01 heimdall/v1/node/node-01/reading genuine
  receive server srv-tello-forge 1 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading genuine"
}

# ---- Logins and transport the broker must refuse ----

# A login with the wrong password is refused.
test_wrong_password_is_refused() {
  publish intruder heimdall/v1/node/node-01/ack nope
  assert_failed
  assert_output_has "not authori"
}

# A client with no login at all is refused.
test_login_without_password_is_refused() {
  ran="publish with no login"
  client mosquitto_pub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -t heimdall/v1/node/node-01/ack -m nope > "$OUT" 2>&1
  status=$?
  assert_failed
  assert_output_has "not authori"
}

# Nothing listens on the plaintext port 1883.
test_plaintext_port_1883_is_closed() {
  ran="publish in plaintext on 1883"
  client mosquitto_pub -h mosquitto -p 1883 -u server -P "$SERVER_PW" \
    -t heimdall/v1/node/node-01/ack -m nope > "$OUT" 2>&1
  status=$?
  assert_failed
  # The client's error wording varies by version ("Connection refused", "Bad
  # file descriptor"), so the proof is the broker's own log: every socket it
  # opened to listen on is port 8883.
  ran="broker log"
  compose logs mosquitto | grep "listen socket on port" > "$OUT"
  if [ ! -s "$OUT" ] || grep -qv "port 8883\.$" "$OUT"; then
    echo "  the broker listens on a port other than 8883, or logged no listener:"
    sed 's/^/    /' "$OUT"
    exit 1
  fi
}

# The TLS port refuses a client that does not speak TLS.
test_port_8883_refuses_plaintext() {
  ran="publish in plaintext on 8883"
  client mosquitto_pub -h mosquitto -p 8883 -u server -P "$SERVER_PW" \
    -t heimdall/v1/node/node-01/ack -m nope > "$OUT" 2>&1
  status=$?
  assert_failed
}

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

# ---- Message size ----

# A message over the broker's size limit is dropped, and the login can still
# publish after it, so one oversized message cannot fill the queue for an
# offline server. A message just under the limit still gets through.
test_oversized_message_is_refused() {
  local near_limit oversized
  near_limit=$(head -c 4000 /dev/zero | tr '\0' n)
  oversized=$(head -c 5000 /dev/zero | tr '\0' x)
  subscribe server srv-size heimdall/v1/node/+/reading
  publish node-01 heimdall/v1/node/node-01/reading "$oversized"
  publish node-01 heimdall/v1/node/node-01/reading "$near_limit"
  publish node-01 heimdall/v1/node/node-01/reading after-oversized
  receive server srv-size 2 heimdall/v1/node/+/reading
  # Each message as its topic and length, so a failure prints a short line.
  awk '{ print $1, length($2) }' "$OUT" > "$OUT.lengths" && mv "$OUT.lengths" "$OUT"
  assert_output "heimdall/v1/node/node-01/reading 4000" \
    "heimdall/v1/node/node-01/reading 15"
}

# A retained message is refused, so no reading or ack can be kept on the
# broker and handed to every later subscriber as if it were new. Nothing in
# Heimdall publishes retained: the node sends retain 0 and acks are not retained.
test_retained_message_is_refused() {
  ran="retained publish as node-01"
  client mosquitto_pub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -u node-01 -P "$NODE_PW" -q 1 -r -t heimdall/v1/node/node-01/reading -m kept-for-later > "$OUT" 2>&1
  status=$?
  assert_failed
  # A subscriber that arrives later gets nothing: a retained message would be
  # sent to it at once.
  ran="a later subscriber, as tello-01"
  client mosquitto_sub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -u tello-01 -P "$(password_for tello-01)" -q 1 -C 1 -W 3 -v \
    -t 'heimdall/v1/node/+/reading' > "$OUT" 2> /dev/null
  assert_output ""
}

# ---- Holding readings for an offline server ----

# Readings queued for an offline server survive a broker restart.
test_queued_readings_survive_a_broker_restart() {
  subscribe server srv-restart heimdall/v1/node/+/reading
  publish node-01 heimdall/v1/node/node-01/reading before-restart-1
  publish node-01 heimdall/v1/node/node-01/reading before-restart-2
  compose restart mosquitto > /dev/null 2>&1
  wait_until_ready
  receive server srv-restart 2 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading before-restart-1" \
    "heimdall/v1/node/node-01/reading before-restart-2"
}

# Another login cannot take the server's session by connecting with the
# server's client id: readings queued for the offline server, and those sent
# after, still reach it (HMDL-62). Without this, the node's login, whose
# password sits in its flash, could empty the server's queue.
test_another_login_cannot_take_the_servers_session() {
  subscribe server heimdall-server heimdall/v1/node/+/reading
  publish node-01 heimdall/v1/node/node-01/reading queued-before
  ran="connect as node-01 with the server's client id"
  client mosquitto_sub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -u node-01 -P "$NODE_PW" -i heimdall-server -t heimdall/v1/node/node-01/ack -E > "$OUT" 2>&1
  status=$?
  assert_status 0
  publish node-01 heimdall/v1/node/node-01/reading sent-after
  receive server heimdall-server 2 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading queued-before" \
    "heimdall/v1/node/node-01/reading sent-after"
}

# The queue limit holds every reading of a server down for the whole 72 h run.
test_queue_holds_a_72_hour_outage_of_readings() {
  # One reading every 5 s for 72 h is 72 * 3600 / 5 = 51840 messages, which
  # the broker must be allowed to queue for one offline client.
  local limit
  limit=$(awk '$1 == "max_queued_messages" { print $2 }' "$INFRA_DIR/mosquitto/mosquitto.conf")
  if [ -z "$limit" ] || [ "$limit" -lt 51840 ]; then
    echo "  max_queued_messages is ${limit:-unset}, expected at least 51840"
    exit 1
  fi
}

start_test_broker
run_all_tests
