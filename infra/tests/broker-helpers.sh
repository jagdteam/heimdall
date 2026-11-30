#!/usr/bin/env bash
# Shared harness for test-broker.sh, sourced after helpers.sh: starts a test
# broker with fresh certificates and random passwords in the scratch folder,
# and runs the Mosquitto command-line clients against it. It never touches a
# real broker, .env, or infra/certs. Needs Docker running.

# The test files that source this one use these names and set $status and
# $ran, which shellcheck cannot see when it checks this file alone (SC2034:
# "appears unused", SC2154: "referenced but not assigned").
# shellcheck disable=SC2034,SC2154

if ! docker info > /dev/null 2>&1; then
  echo "FAIL test-broker: Docker is not running; these tests start a broker in Docker"
  exit 1
fi

COMPOSE_FILE="$INFRA_DIR/docker-compose.yml"
PROJECT=heimdall-test
NETWORK="${PROJECT}_default"
CERTS="$TEST_ROOT/make-certs/certs"
ENV_FILE="$TEST_ROOT/test.env"

# The client tools come from the same image as the broker, read from the
# compose file so the two can never differ.
IMAGE=$(awk '$1 == "image:" && $2 ~ /^eclipse-mosquitto/ { print $2 }' "$COMPOSE_FILE")

# One random password per login for this run only, never written outside the scratch folder.
SERVER_PW=$(openssl rand -hex 16)
NODE_PW=$(openssl rand -hex 16)
TELLO_PW=$(openssl rand -hex 16)
FLOOR_VIEW_PW=$(openssl rand -hex 16)

# Writes the env file the test broker reads, with the given value for the
# server's password. A host port other than 8883 keeps a real broker on this
# machine running untouched. A test may set its own FLOOR_VIEW_PW with local
# first, to start a broker with a bad floor-view password.
write_env_file() {
  {
    printf '%s=%s\n' MQTT_PORT 18883
    printf '%s=%s\n' MQTT_PASSWORD "$1"
    printf '%s=%s\n' MQTT_NODE_01_PASSWORD "$NODE_PW"
    printf '%s=%s\n' MQTT_TELLO_01_PASSWORD "$TELLO_PW"
    printf '%s=%s\n' MQTT_FLOOR_VIEW_PASSWORD "$FLOOR_VIEW_PW"
  } > "$2"
}

# Writes the ACL the test broker uses: a copy of infra/mosquitto/acl, then
# server rights to publish each node's state and each drone's altitude, so the
# tests can show what floor-view receives. They stand in for the server's own
# rules for those topics, which come with the server's code for them
# (docs/data-schema.md, Server to drone laptop). The file is rewritten in
# place, so a running broker's mount keeps pointing at it.
write_test_acl() {
  {
    cat "$INFRA_DIR/mosquitto/acl"
    printf '\n# Test only: the server publishes node state and drone altitude.\n'
    printf 'user server\ntopic write heimdall/v1/node/+/state\n'
    printf 'topic write heimdall/v1/drone/+/altitude\n'
  } > "$TEST_ROOT/test-acl"
}

# Writes a compose override file that mounts the given folder as the broker's
# certificates in place of infra/certs, and the test access rules
# (write_test_acl) in place of infra/mosquitto/acl, and prints its path.
# Compose replaces a mount when an override names the same path inside the container.
certs_override() {
  local file
  file="$TEST_ROOT/certs-override-$(basename "$(dirname "$1")").yml"
  write_test_acl
  printf 'services:\n  mosquitto:\n    volumes:\n      - "%s:/certs:ro"\n      - "%s:/acl:ro"\n' \
    "$1" "$TEST_ROOT/test-acl" > "$file"
  printf '%s' "$file"
}

# Runs docker compose as the given project, with the given env file and
# certificate folder. Compose lets a shell variable override the same key in
# --env-file, so every variable docker-compose.yml fills in, such as MQTT_PORT
# or MQTT_PASSWORD, is removed from the environment first: a real .env
# exported in the shell must never reach a test broker.
compose_as() {
  local project=$1 env_file=$2 certs=$3 override
  shift 3
  override=$(certs_override "$certs")
  (
    # The names are split on purpose, one variable name per word (SC2046), and
    # the $ in the pattern is a literal one to match in the file (SC2016).
    # shellcheck disable=SC2046,SC2016
    unset $(grep -o '\${[A-Z0-9_]*' "$COMPOSE_FILE" | sed 's/^\${//' | sort -u)
    exec docker compose -p "$project" -f "$COMPOSE_FILE" -f "$override" --env-file "$env_file" "$@"
  )
}

# Runs docker compose for the test broker.
compose() {
  compose_as "$PROJECT" "$ENV_FILE" "$CERTS" "$@"
}

# Prints the password of the given login; any other name gets a wrong one.
password_for() {
  case $1 in
    server) printf '%s' "$SERVER_PW" ;;
    node-01) printf '%s' "$NODE_PW" ;;
    tello-01) printf '%s' "$TELLO_PW" ;;
    floor-view) printf '%s' "$FLOOR_VIEW_PW" ;;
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

# Starts a fresh persistent session for the given login and client id,
# subscribed at QoS 1 to each topic given, then disconnects. The broker keeps
# the session and queues what arrives for it until the client comes back.
# The broker names each session after its login (use_username_as_clientid),
# so every test using a login shares one session: a clean login first throws
# away whatever an earlier test left in it.
subscribe() {
  local login=$1 id=$2 topic topics=()
  shift 2
  for topic in "$@"; do topics+=(-t "$topic"); done
  client mosquitto_sub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -u "$login" -P "$(password_for "$login")" -i "$id" -q 1 -E "${topics[@]}" > /dev/null 2>&1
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
# run against a broker that is still starting. It logs in as tello-01, which
# no test that restarts the broker uses: a clean login as a test's own login
# would throw away the session that test is waiting on. The publish itself is
# refused by the ACL; only the login matters.
wait_until_ready() {
  local tries
  for tries in $(seq 30); do
    if client mosquitto_pub -h mosquitto -p 8883 --cafile /certs/ca.crt \
      -u tello-01 -P "$TELLO_PW" -t heimdall/v1/node/ready-check/ack -m ready > /dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  echo "FAIL test-broker: the broker did not accept a login within $tries s"
  compose logs mosquitto
  exit 1
}

# Makes the test certificates with a copy of make-certs.sh in the scratch
# folder, starts the test broker, and waits for it. The broker is removed
# however the run ends.
start_test_broker() {
  trap 'compose down -v > /dev/null 2>&1; rm -rf "$TEST_ROOT"' EXIT
  mkdir -p "$TEST_ROOT/make-certs"
  cp "$INFRA_DIR/make-certs.sh" "$TEST_ROOT/make-certs/"
  if ! bash "$TEST_ROOT/make-certs/make-certs.sh" > /dev/null 2>&1; then
    echo "FAIL test-broker: make-certs.sh failed; run bash infra/tests/test-make-certs.sh"
    exit 1
  fi
  write_env_file "$SERVER_PW" "$ENV_FILE"
  # Only the broker: InfluxDB and Grafana have their own tests (test-stack.sh).
  if ! compose up -d mosquitto > "$TEST_ROOT/up.out" 2>&1; then
    echo "FAIL test-broker: docker compose up failed:"
    sed 's/^/  /' "$TEST_ROOT/up.out"
    exit 1
  fi
  wait_until_ready
}
