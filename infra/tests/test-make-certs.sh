#!/usr/bin/env bash
# Tests for infra/make-certs.sh: it must make a local certificate authority
# (CA) and a broker certificate that the CA signed, name every host the node
# or the server may use in that certificate, keep private keys readable only
# by their owner, and keep the same CA when run again, so a node that trusts
# it never needs a new firmware build for a new broker address.
# Run from the repo root: bash infra/tests/test-make-certs.sh

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# shellcheck disable=SC2329

# shellcheck source-path=SCRIPTDIR source=helpers.sh
source "$(dirname "$0")/helpers.sh" || exit 1

MAKE_CERTS="$INFRA_DIR/make-certs.sh"

# Runs make-certs.sh into ./certs with the given extra hosts. Its exit code
# goes in $status and its output in the file $OUT.
run_make_certs() {
  ran="make-certs $*"
  BROKER_CERTS_DIR="$PWD/certs" bash "$MAKE_CERTS" "$@" > "$OUT" 2>&1
  status=$?
}

# Prints the broker certificate's subject alternative names, one per line,
# such as "DNS:localhost" or "IP Address:127.0.0.1".
broker_names() {
  openssl x509 -in certs/broker.crt -noout -text \
    | awk '/Subject Alternative Name/ { getline; print }' \
    | tr ',' '\n' | sed 's/^ *//'
}

# Fails the test unless the broker certificate names the given entry.
assert_names() {
  if ! broker_names | grep -qxF -- "$1"; then
    echo "  broker certificate does not name $1; it names:"
    broker_names | sed 's/^/    /'
    exit 1
  fi
}

# Prints a file's permission bits as three octal digits, such as 600, on
# macOS (stat -f) and on Linux and Git for Windows (stat -c).
mode_of() {
  stat -f '%Lp' "$1" 2> /dev/null || stat -c '%a' "$1"
}

test_makes_a_ca_and_a_broker_certificate_it_signed() {
  run_make_certs
  assert_status 0
  ran="openssl verify"
  openssl verify -CAfile certs/ca.crt certs/broker.crt > "$OUT" 2>&1
  status=$?
  assert_status 0
}

test_broker_certificate_names_local_and_compose_hosts() {
  run_make_certs
  assert_status 0
  # localhost and 127.0.0.1 for a server on the same machine; mosquitto for a
  # client container on the compose network, which reaches the broker by its service name.
  assert_names "DNS:localhost"
  assert_names "IP Address:127.0.0.1"
  assert_names "DNS:mosquitto"
}

test_broker_certificate_names_each_extra_host() {
  run_make_certs 192.168.1.50 heimdall-box.local
  assert_status 0
  assert_names "IP Address:192.168.1.50"
  assert_names "DNS:heimdall-box.local"
}

test_broker_certificate_is_for_servers_only() {
  run_make_certs
  assert_status 0
  ran="openssl x509 -text"
  openssl x509 -in certs/broker.crt -noout -text > "$OUT"
  # Not a CA, so the broker's key cannot sign other certificates, and only
  # good for proving a server's identity.
  assert_output_has "CA:FALSE"
  assert_output_has "TLS Web Server Authentication"
}

test_private_keys_are_readable_only_by_their_owner() {
  run_make_certs
  assert_status 0
  local key
  for key in certs/ca.key certs/broker.key; do
    if [ "$(mode_of "$key")" != 600 ]; then
      echo "  $key has mode $(mode_of "$key"), expected 600"
      exit 1
    fi
  done
}

test_running_again_keeps_the_ca_and_adds_the_new_host() {
  run_make_certs
  assert_status 0
  local first_ca
  first_ca=$(openssl x509 -in certs/ca.crt -noout -fingerprint -sha256)
  run_make_certs 10.0.0.7
  assert_status 0
  if [ "$(openssl x509 -in certs/ca.crt -noout -fingerprint -sha256)" != "$first_ca" ]; then
    echo "  the second run replaced the CA; a node that trusts the first one would be locked out"
    exit 1
  fi
  assert_names "IP Address:10.0.0.7"
  ran="openssl verify"
  openssl verify -CAfile certs/ca.crt certs/broker.crt > "$OUT" 2>&1
  status=$?
  assert_status 0
}

run_all_tests
