# shellcheck shell=sh
# Sourced by the start scripts of InfluxDB (influxdb/start.sh) and Grafana
# (grafana/start.sh) inside their containers. The broker has its own,
# stricter check in mosquitto/start.sh, since its password file cannot hold
# some characters.

# Stops the container with a message naming the .env key unless the given
# value is a usable password: not the .env.example placeholder change-me, so
# no service ever runs with a password anyone reading the repo knows, and at
# least 8 characters, the shortest InfluxDB takes, so a short one fails here
# with this message instead of deep inside InfluxDB's setup.
require_password() {
  case $2 in
    change-me)
      echo "start: $1 is still change-me; set a real password in .env (openssl rand -hex 24 makes one)" >&2
      exit 1
      ;;
  esac
  if [ "${#2}" -lt 8 ]; then
    echo "start: $1 is empty or shorter than 8 characters; set a real password in .env (openssl rand -hex 24 makes one)" >&2
    exit 1
  fi
}
