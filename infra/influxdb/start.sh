#!/bin/sh
# Runs inside the InfluxDB container each time it starts: refuses missing or
# placeholder passwords, then hands over to the image's own entrypoint. On the
# first start, with an empty data volume, that entrypoint makes the admin
# login, the org, and the bucket, then runs grafana-login.sh; later starts
# find the data and go straight to InfluxDB.
set -eu

# shellcheck source-path=SCRIPTDIR source=../require-password.sh
. /require-password.sh

# Compose passes INFLUXDB_ADMIN_PASSWORD from .env as the image's own name for it.
require_password INFLUXDB_ADMIN_PASSWORD "${DOCKER_INFLUXDB_INIT_PASSWORD:-}"
require_password GRAFANA_INFLUXDB_PASSWORD "${GRAFANA_INFLUXDB_PASSWORD:-}"

exec /entrypoint.sh influxd
