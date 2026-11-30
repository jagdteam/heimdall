#!/bin/sh
# Runs inside the Mosquitto container each time it starts, before the broker:
# refuses missing or placeholder passwords, writes the hashed password file
# from the passwords compose passes in from .env, copies the access rules and
# the TLS files where only the broker's own user can read them, then starts the broker without the
# passwords in its environment. Everything it writes goes to /mosquitto/run,
# a tmpfs (memory only) mount, so nothing is left on disk when the container stops.
set -eu

RUN_DIR=/mosquitto/run

# Stops the container with a message naming the variable unless the given
# value is a usable password: not empty, not the .env.example placeholder
# change-me (no default credentials), without a colon or a line break, which
# would break the password file's one "name:password" line per login, and
# without a $. Compose reads a $ in .env as the start of a variable and the
# server's .env reader does not, so the broker and the server would end up
# with different passwords. A single $ never arrives here (Compose has already
# replaced it), so .env.example also asks for letters and digits only. It must
# also be at least 8 characters, the same floor InfluxDB and Grafana keep
# (infra/require-password.sh), so no broker login is weaker than theirs.
require_password() {
  name=$1
  value=$2
  case $value in
    '' | change-me)
      echo "start: $name is empty or still change-me; set a real password in .env (openssl rand -hex 24 makes one)" >&2
      exit 1
      ;;
    *:* | *'
'*)
      echo "start: $name contains a colon or a line break, which the password file cannot hold" >&2
      exit 1
      ;;
    *'$'*)
      echo "start: $name contains a \$, which Docker Compose and the server read differently; use letters and digits only" >&2
      exit 1
      ;;
  esac
  if [ "${#value}" -lt 8 ]; then
    echo "start: $name is shorter than 8 characters; set a real password in .env (openssl rand -hex 24 makes one)" >&2
    exit 1
  fi
}

require_password MQTT_PASSWORD "${MQTT_PASSWORD:-}"
require_password MQTT_NODE_01_PASSWORD "${MQTT_NODE_01_PASSWORD:-}"
# The drone laptop's login is optional until step 7: empty means no login.
if [ -n "${MQTT_TELLO_01_PASSWORD:-}" ]; then
  require_password MQTT_TELLO_01_PASSWORD "$MQTT_TELLO_01_PASSWORD"
fi
# The floor display's read-only login is optional too: empty means no login.
if [ -n "${MQTT_FLOOR_VIEW_PASSWORD:-}" ]; then
  require_password MQTT_FLOOR_VIEW_PASSWORD "$MQTT_FLOOR_VIEW_PASSWORD"
fi

# New files are readable only by their owner.
umask 077

# One "name:password" line per login, then mosquitto_passwd -U replaces each
# password with its hash in place. The names match the users in acl.
{
  printf 'server:%s\n' "$MQTT_PASSWORD"
  printf 'node-01:%s\n' "$MQTT_NODE_01_PASSWORD"
  if [ -n "${MQTT_TELLO_01_PASSWORD:-}" ]; then
    printf 'tello-01:%s\n' "$MQTT_TELLO_01_PASSWORD"
  fi
  if [ -n "${MQTT_FLOOR_VIEW_PASSWORD:-}" ]; then
    printf 'floor-view:%s\n' "$MQTT_FLOOR_VIEW_PASSWORD"
  fi
} > "$RUN_DIR/passwords"
mosquitto_passwd -U "$RUN_DIR/passwords"

# Docker mounts an empty folder when infra/certs was never made, so say what
# to run instead of letting cp fail with a bare "can't stat".
for file in ca.crt broker.crt broker.key; do
  if [ ! -f "/certs/$file" ]; then
    echo "start: /certs/$file is missing; run bash infra/make-certs.sh first (infra/README.md)" >&2
    exit 1
  fi
done

# The access rules and certificates arrive read-only, owned by the host user
# and often readable by everyone. Copies that only the broker's own user
# (mosquitto) can read fix both; Mosquitto 2.1 warns that later versions will
# refuse to load an access rules file other users can read.
cp /acl /certs/ca.crt /certs/broker.crt /certs/broker.key "$RUN_DIR/"
chmod 600 "$RUN_DIR"/*
chown mosquitto:mosquitto "$RUN_DIR"/*

# The broker never needs the plain passwords again.
unset MQTT_PASSWORD MQTT_NODE_01_PASSWORD MQTT_TELLO_01_PASSWORD MQTT_FLOOR_VIEW_PASSWORD

# The image's own entrypoint gives the data volume to the mosquitto user,
# then runs the broker, which drops from root to that user once started.
exec /docker-entrypoint.sh mosquitto -c /mosquitto/config/mosquitto.conf
