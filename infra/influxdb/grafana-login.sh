#!/bin/sh
# Runs once, on InfluxDB's first start, after the image's entrypoint has made
# the org and the bucket and while its influx command-line client is logged in
# as the admin. Gives Grafana its own login that can only read the bucket, so
# the dashboard never holds the admin's all-access token.
set -eu

# Grafana's queries are InfluxQL, which finds a bucket by a database name:
# map the bucket's own name to it.
influx v1 dbrp create --bucket-id "$DOCKER_INFLUXDB_INIT_BUCKET_ID" \
  --db "$DOCKER_INFLUXDB_INIT_BUCKET" --rp autogen --default > /dev/null

# A v1 login, since only these take a password we choose (from .env); InfluxDB
# always makes up an API token's value itself.
influx v1 auth create --username grafana --password "$GRAFANA_INFLUXDB_PASSWORD" \
  --read-bucket "$DOCKER_INFLUXDB_INIT_BUCKET_ID" --description "Grafana, read only" > /dev/null

echo "grafana-login: made the read-only login grafana for bucket $DOCKER_INFLUXDB_INIT_BUCKET"
