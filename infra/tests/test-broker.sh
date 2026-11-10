#!/usr/bin/env bash
# Tests for the Mosquitto broker in infra/docker-compose.yml: each login may
# publish and read exactly the topics docs/adr/0005 gives it, the broker
# refuses wrong or missing passwords, plaintext, and placeholder passwords,
# and readings queued for an offline server survive a broker restart.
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

if ! docker info > /dev/null 2>&1; then
  echo "FAIL test-broker: Docker is not running; these tests start a broker in Docker"
  exit 1
fi

COMPOSE_FILE="$INFRA_DIR/docker-compose.yml"
PROJECT=heimdall-test
NETWORK="${PROJECT}_default"
CERTS="$TEST_ROOT/certs"
ENV_FILE="$TEST_ROOT/test.env"

# The client tools come from the same image as the broker, read from the
# compose file so the two can never differ.
IMAGE=$(awk '$1 == "image:" && $2 ~ /^eclipse-mosquitto/ { print $2 }' "$COMPOSE_FILE")

# One random password per login for this run only, never written outside the scratch folder.
SERVER_PW=$(openssl rand -hex 16)
NODE_PW=$(openssl rand -hex 16)
TELLO_PW=$(openssl rand -hex 16)

# ---- Running the broker and its clients ----

# Writes the env file the test broker reads, with the given value for the
# server's password. A host port other than 8883 keeps a real broker on this
# machine running untouched.
write_env_file() {
  {
    printf '%s=%s\n' MQTT_PORT 18883
    printf '%s=%s\n' BROKER_CERTS_DIR "$CERTS"
    printf '%s=%s\n' MQTT_PASSWORD "$1"
    printf '%s=%s\n' MQTT_NODE_01_PASSWORD "$NODE_PW"
    printf '%s=%s\n' MQTT_TELLO_01_PASSWORD "$TELLO_PW"
  } > "$2"
}

# Runs docker compose for the test project with the test env file.
compose() {
  docker compose -p "$PROJECT" -f "$COMPOSE_FILE" --env-file "$ENV_FILE" "$@"
}

# Prints the password of the given login; any other name gets a wrong one.
password_for() {
  case $1 in
    server) printf '%s' "$SERVER_PW" ;;
    node-01) printf '%s' "$NODE_PW" ;;
    tello-01) printf '%s' "$TELLO_PW" ;;
    *) printf '%s' "not-the-password" ;;
  esac
}

# Runs one Mosquitto command-line client in a throwaway container on the test
# broker's network, where the broker's name is mosquitto, with the test CA mounted.
client() {
  docker run --rm --network "$NETWORK" -v "$CERTS:/certs:ro" "$IMAGE" "$@"
}

# Publishes one message at QoS 1 over TLS as the given login. Its exit code
# goes in $status and its output in the file $OUT.
publish() {
  local login=$1 topic=$2 message=$3
  ran="publish as $login to $topic"
  client mosquitto_pub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -u "$login" -P "$(password_for "$login")" -q 1 -t "$topic" -m "$message" > "$OUT" 2>&1
  status=$?
}

# Starts a persistent session for the given login and client id, subscribed
# at QoS 1 to each topic given, then disconnects. The broker keeps the
# session and queues what arrives for it until the client comes back.
subscribe() {
  local login=$1 id=$2 topic topics=()
  shift 2
  for topic in "$@"; do topics+=(-t "$topic"); done
  client mosquitto_sub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -u "$login" -P "$(password_for "$login")" -i "$id" -c -q 1 -E "${topics[@]}" > /dev/null 2>&1
}

# Reconnects the session started by subscribe and writes each message it
# receives in 3 s to the file $OUT as "topic payload". It asks for one more
# message than the test expects, so an extra one that should have been
# refused shows up instead of being cut off.
receive() {
  local login=$1 id=$2 expected=$3 topic topics=()
  shift 3
  for topic in "$@"; do topics+=(-t "$topic"); done
  ran="receive as $login ($id)"
  client mosquitto_sub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -u "$login" -P "$(password_for "$login")" -i "$id" -c -q 1 \
    -C $((expected + 1)) -W 3 -v "${topics[@]}" > "$OUT" 2> /dev/null
}

# Waits up to 30 s for the broker to take a login over TLS, so tests never
# run against a broker that is still starting.
wait_until_ready() {
  local tries
  for tries in $(seq 30); do
    if client mosquitto_pub -h mosquitto -p 8883 --cafile /certs/ca.crt \
      -u server -P "$SERVER_PW" -t heimdall/v1/node/ready-check/ack -m ready > /dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  echo "FAIL test-broker: the broker did not accept a login within $tries s"
  compose logs mosquitto
  exit 1
}

# ---- Delivery between the logins, as docs/adr/0005 lists them ----

test_node_reading_reaches_the_server() {
  subscribe server srv-reading heimdall/v1/node/+/reading
  publish node-01 heimdall/v1/node/node-01/reading reading-1
  receive server srv-reading 1 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading reading-1"
}

test_server_ack_reaches_its_node() {
  subscribe node-01 node-ack heimdall/v1/node/node-01/ack
  publish server heimdall/v1/node/node-01/ack ack-1
  receive node-01 node-ack 1 heimdall/v1/node/node-01/ack
  assert_output "heimdall/v1/node/node-01/ack ack-1"
}

test_drone_state_reaches_the_server() {
  subscribe server srv-drone heimdall/v1/drone/+/state
  publish tello-01 heimdall/v1/drone/tello-01/state state-1
  receive server srv-drone 1 heimdall/v1/drone/+/state
  assert_output "heimdall/v1/drone/tello-01/state state-1"
}

test_drone_laptop_reads_node_readings() {
  subscribe tello-01 tello-readings heimdall/v1/node/+/reading
  publish node-01 heimdall/v1/node/node-01/reading reading-2
  receive tello-01 tello-readings 1 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading reading-2"
}

# ---- What each login must not do ----

test_node_cannot_publish_as_another_node() {
  subscribe server srv-other-node heimdall/v1/node/+/reading
  publish node-01 heimdall/v1/node/node-02/reading forged
  publish node-01 heimdall/v1/node/node-01/reading genuine
  receive server srv-other-node 1 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading genuine"
}

test_node_cannot_read_another_nodes_acks() {
  subscribe node-01 node-other-ack heimdall/v1/node/node-02/ack heimdall/v1/node/node-01/ack
  publish server heimdall/v1/node/node-02/ack not-yours
  publish server heimdall/v1/node/node-01/ack yours
  receive node-01 node-other-ack 1 heimdall/v1/node/node-02/ack heimdall/v1/node/node-01/ack
  assert_output "heimdall/v1/node/node-01/ack yours"
}

test_node_cannot_ack_itself() {
  subscribe node-01 node-self-ack heimdall/v1/node/node-01/ack
  publish node-01 heimdall/v1/node/node-01/ack self-made
  publish server heimdall/v1/node/node-01/ack from-server
  receive node-01 node-self-ack 1 heimdall/v1/node/node-01/ack
  assert_output "heimdall/v1/node/node-01/ack from-server"
}

test_server_cannot_publish_readings() {
  subscribe server srv-forge heimdall/v1/node/+/reading
  publish server heimdall/v1/node/node-01/reading forged
  publish node-01 heimdall/v1/node/node-01/reading genuine
  receive server srv-forge 1 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading genuine"
}

test_drone_laptop_cannot_publish_readings() {
  subscribe server srv-tello-forge heimdall/v1/node/+/reading
  publish tello-01 heimdall/v1/node/node-01/reading forged
  publish node-01 heimdall/v1/node/node-01/reading genuine
  receive server srv-tello-forge 1 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading genuine"
}

# ---- Logins and transport the broker must refuse ----

test_wrong_password_is_refused() {
  publish intruder heimdall/v1/node/node-01/ack nope
  assert_failed
  assert_output_has "not authori"
}

test_login_without_password_is_refused() {
  ran="publish with no login"
  client mosquitto_pub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -t heimdall/v1/node/node-01/ack -m nope > "$OUT" 2>&1
  status=$?
  assert_failed
  assert_output_has "not authori"
}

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

test_port_8883_refuses_plaintext() {
  ran="publish in plaintext on 8883"
  client mosquitto_pub -h mosquitto -p 8883 -u server -P "$SERVER_PW" \
    -t heimdall/v1/node/node-01/ack -m nope > "$OUT" 2>&1
  status=$?
  assert_failed
}

test_placeholder_password_stops_the_broker_at_start() {
  # A second, throwaway project, so the running test broker is not touched.
  local bad_env="$TEST_ROOT/bad.env"
  write_env_file change-me "$bad_env"
  ran="start with MQTT_PASSWORD=change-me"
  docker compose -p heimdall-test-bad -f "$COMPOSE_FILE" --env-file "$bad_env" \
    run --rm mosquitto > "$OUT" 2>&1
  status=$?
  docker compose -p heimdall-test-bad -f "$COMPOSE_FILE" --env-file "$bad_env" down -v > /dev/null 2>&1
  assert_failed
  assert_output_has "MQTT_PASSWORD"
}

test_missing_certificates_stop_the_broker_at_start() {
  # Real passwords but an empty certificate folder, as when make-certs.sh was skipped.
  local bad_env="$TEST_ROOT/no-certs.env"
  write_env_file "$SERVER_PW" "$bad_env"
  mkdir -p "$TEST_ROOT/empty-certs"
  printf '%s=%s\n' BROKER_CERTS_DIR "$TEST_ROOT/empty-certs" >> "$bad_env"
  ran="start with no certificates"
  docker compose -p heimdall-test-bad -f "$COMPOSE_FILE" --env-file "$bad_env" \
    run --rm mosquitto > "$OUT" 2>&1
  status=$?
  docker compose -p heimdall-test-bad -f "$COMPOSE_FILE" --env-file "$bad_env" down -v > /dev/null 2>&1
  assert_failed
  assert_output_has "make-certs.sh"
}

# ---- Holding readings for an offline server ----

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

# ---- Start the test broker, run the tests, always remove the broker ----

trap 'compose down -v > /dev/null 2>&1; rm -rf "$TEST_ROOT"' EXIT
if ! BROKER_CERTS_DIR="$CERTS" bash "$INFRA_DIR/make-certs.sh" > /dev/null 2>&1; then
  echo "FAIL test-broker: make-certs.sh failed; run bash infra/tests/test-make-certs.sh"
  exit 1
fi
write_env_file "$SERVER_PW" "$ENV_FILE"
if ! compose up -d > "$TEST_ROOT/up.out" 2>&1; then
  echo "FAIL test-broker: docker compose up failed:"
  sed 's/^/  /' "$TEST_ROOT/up.out"
  exit 1
fi
wait_until_ready
run_all_tests
