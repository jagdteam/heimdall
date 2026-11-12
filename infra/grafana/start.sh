#!/bin/sh
# Runs inside the Grafana container each time it starts: refuses missing or
# placeholder passwords, then starts Grafana with the image's own start script.
set -eu

# shellcheck source-path=SCRIPTDIR source=../require-password.sh
. /require-password.sh

# Compose passes GRAFANA_ADMIN_PASSWORD from .env as Grafana's own name for it.
require_password GRAFANA_ADMIN_PASSWORD "${GF_SECURITY_ADMIN_PASSWORD:-}"
require_password GRAFANA_INFLUXDB_PASSWORD "${GRAFANA_INFLUXDB_PASSWORD:-}"

exec /run.sh
