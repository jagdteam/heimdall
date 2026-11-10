#!/usr/bin/env bash
# Makes the TLS files the broker needs: a local certificate authority (CA)
# and a broker certificate the CA signs. The node and the server trust the CA
# (ca.crt), so they can check they are talking to our broker.
#
# Run it again with a new address, such as the 72 h run machine's IP, and it
# keeps the CA and only makes a new broker certificate, so the node, which has
# the CA built in, needs no new firmware.
#
# Usage, from the repo root: bash infra/make-certs.sh [extra host or IP ...]
# The broker certificate always names localhost, 127.0.0.1, and mosquitto (the
# broker's name on the compose network); give each address the node or the
# server uses to reach this machine as an extra argument.
#
# Always writes to certs/ next to this script, infra/certs/ (gitignored),
# which is the folder docker-compose.yml mounts into the broker:
#   ca.crt      the CA certificate; public, given to the node and the server
#   ca.key      the CA's private key; never leaves this machine
#   broker.crt  the broker's certificate, signed by the CA
#   broker.key  the broker's private key
set -euo pipefail

# Both certificates last 825 days, well past the course's end in December 2026,
# so nothing expires during the 72 h run or the checkoff.
DAYS=825

out="$(cd "$(dirname "$0")" && pwd)/certs"
mkdir -p "$out"
cd "$out"

# New files are readable only by their owner, so private keys are never
# readable by others, even for a moment.
umask 077

# One OpenSSL config file per certificate, written fresh each run and deleted
# on exit. A config file, rather than -addext or -subj, works the same with
# OpenSSL 3 (Linux, Git for Windows) and LibreSSL (macOS's built-in openssl),
# and Git for Windows bash cannot rewrite it the way it rewrites a -subj
# argument that starts with /.
ca_config=$(mktemp)
broker_config=$(mktemp)
trap 'rm -f "$ca_config" "$broker_config" broker.csr' EXIT

# Prints the subjectAltName entries: the fixed names, then one per extra
# argument, as IP for a dotted number and DNS for anything else.
alt_names() {
  local dns=3 ip=2 host
  printf 'DNS.1 = localhost\nDNS.2 = mosquitto\nIP.1 = 127.0.0.1\n'
  for host in "$@"; do
    if [[ $host =~ ^[0-9]+(\.[0-9]+){3}$ ]]; then
      printf 'IP.%d = %s\n' "$ip" "$host"
      ip=$((ip + 1))
    else
      printf 'DNS.%d = %s\n' "$dns" "$host"
      dns=$((dns + 1))
    fi
  done
}

# Prints an OpenSSL config for a certificate whose common name (CN) is the
# first argument, naming the extra hosts that follow in [alt].
# ca: may sign certificates and nothing else.
# broker: may only prove a server's identity, for the names in [alt].
config_for() {
  cat <<EOF
[req]
distinguished_name = dn
prompt = no
[dn]
CN = $1
[ca]
basicConstraints = critical, CA:TRUE
keyUsage = critical, keyCertSign, cRLSign
subjectKeyIdentifier = hash
[broker]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = @alt
[alt]
$(alt_names "${@:2}")
EOF
}

config_for "heimdall local CA" "$@" > "$ca_config"
config_for "heimdall broker" "$@" > "$broker_config"

# The CA is made once. Replacing it would lock out every node that has the
# old one built in, so an existing CA is always kept.
if [ -f ca.crt ] && [ -f ca.key ]; then
  echo "make-certs: keeping the existing CA in $out"
else
  # P-256 keys: the curve the ATECC608A and the ESP32's TLS library both use.
  openssl ecparam -name prime256v1 -genkey -noout -out ca.key
  openssl req -x509 -new -key ca.key -sha256 -days "$DAYS" \
    -config "$ca_config" -extensions ca -out ca.crt
  echo "make-certs: made a new CA in $out"
fi

# A new broker key and certificate every run, so a new address takes effect.
# A random 16-byte serial number, so no two broker certificates share one.
openssl ecparam -name prime256v1 -genkey -noout -out broker.key
openssl req -new -key broker.key -config "$broker_config" -out broker.csr
openssl x509 -req -in broker.csr -CA ca.crt -CAkey ca.key -set_serial "0x$(openssl rand -hex 16)" \
  -sha256 -days "$DAYS" -extfile "$broker_config" -extensions broker -out broker.crt

# Certificates are public; only the keys stay owner-only.
chmod 600 ca.key broker.key
chmod 644 ca.crt broker.crt
echo "make-certs: made broker.crt for localhost, 127.0.0.1, mosquitto, and extra hosts: ${*:-none}"
