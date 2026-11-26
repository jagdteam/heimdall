#!/usr/bin/env bash
# Tests for the dashboard in dashboard/, in the stack from
# infra/docker-compose.yml: it loads with no clicking, its live panels follow
# the readings and blank when they stop, its history never joins a gap,
# uncorrected drone heights stand out, and the ceiling alert follows the
# server's call.
#
# Starts its own stack as the compose project heimdall-dashboard-test, with
# fresh certificates and random passwords in a scratch folder, so it never
# touches a real stack, .env, or infra/certs. Needs Docker running.
# Run from the repo root: bash infra/tests/test-dashboard.sh

# shellcheck source-path=SCRIPTDIR source=helpers.sh
source "$(dirname "$0")/helpers.sh" || exit 1
# shellcheck source-path=SCRIPTDIR source=broker-helpers.sh
source "$(dirname "$0")/broker-helpers.sh" || exit 1

# A project and host ports of its own, apart from the real stack's and every
# other test file's, so any of them can run at the same time.
PROJECT=heimdall-dashboard-test
NETWORK="${PROJECT}_default"
MQTT_TEST_PORT=18885
GRAFANA_PORT=13001
INFLUXDB_PORT=18087

# shellcheck source-path=SCRIPTDIR source=stack-helpers.sh
source "$(dirname "$0")/stack-helpers.sh" || exit 1

# shellcheck source-path=SCRIPTDIR source=dashboard-helpers.sh
source "$(dirname "$0")/dashboard-helpers.sh" || exit 1
# The tests, in files of their own. run_all_tests runs them in name order,
# whichever file defines them, so the order does not depend on this one.
# shellcheck source-path=SCRIPTDIR source=dashboard-tests-live.sh
source "$(dirname "$0")/dashboard-tests-live.sh" || exit 1
# shellcheck source-path=SCRIPTDIR source=dashboard-tests-run.sh
source "$(dirname "$0")/dashboard-tests-run.sh" || exit 1
# shellcheck source-path=SCRIPTDIR source=dashboard-tests-drone.sh
source "$(dirname "$0")/dashboard-tests-drone.sh" || exit 1

start_test_stack test-dashboard
run_all_tests
