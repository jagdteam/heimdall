#!/bin/sh
# Run by hand once, inside the InfluxDB container (infra/README.md, step 4),
# while its influx command-line client is logged in as the admin. Prints a new
# API token for the server that can read and write the bucket and nothing
# else: the server writes every reading, and at start reads back the last
# accepted (boot, seq) so a restart does not reopen replays
# (docs/data-schema.md). InfluxDB makes up a token's value itself, so it
# cannot come from .env.
set -eu

# Each step is its own command, not a pipe, so set -e stops on any failure.
buckets=$(influx bucket list -n "$DOCKER_INFLUXDB_INIT_BUCKET" --hide-headers)
bucket_id=$(printf '%s\n' "$buckets" | cut -f 1)
if [ -z "$bucket_id" ]; then
  echo "server-token: found no bucket $DOCKER_INFLUXDB_INIT_BUCKET" >&2
  exit 1
fi
auth=$(influx auth create --description server --read-bucket "$bucket_id" \
  --write-bucket "$bucket_id" --hide-headers)
printf '%s\n' "$auth" | cut -f 3
