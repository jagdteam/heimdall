#!/usr/bin/env bash
# The server-to-laptop part of the broker tests in test-broker.sh, sourced by
# it after broker-helpers.sh (docs/data-schema.md, Server to drone laptop):
# the server publishes each node's state and each drone's altitude, the
# drone laptop reads every node's state and only its own drone's altitude,
# and no login but the server may publish either.
#
# Defines test_ functions only; test-broker.sh starts the test broker and runs
# them in name order, whichever file defines them.

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# shellcheck disable=SC2329

# The server's node state and drone altitude reach the drone laptop.
test_laptop_reads_node_state_and_its_altitude() {
  subscribe tello-01 tl-feed heimdall/v1/node/+/state heimdall/v1/drone/tello-01/altitude
  publish server heimdall/v1/node/node-01/state state-1
  publish server heimdall/v1/drone/tello-01/altitude altitude-1
  receive tello-01 tl-feed 2 heimdall/v1/node/+/state heimdall/v1/drone/tello-01/altitude
  assert_output "heimdall/v1/node/node-01/state state-1" \
    "heimdall/v1/drone/tello-01/altitude altitude-1"
}

# The drone laptop hears only its own drone's altitude: another drone's,
# sent first, never arrives, and its own sent after it does.
test_laptop_cannot_read_another_drones_altitude() {
  subscribe tello-01 tl-other heimdall/v1/drone/tello-02/altitude heimdall/v1/drone/tello-01/altitude
  publish server heimdall/v1/drone/tello-02/altitude not-yours
  publish server heimdall/v1/drone/tello-01/altitude yours
  receive tello-01 tl-other 1 heimdall/v1/drone/tello-02/altitude heimdall/v1/drone/tello-01/altitude
  assert_output "heimdall/v1/drone/tello-01/altitude yours"
}

# Only the server publishes node state and drone altitude: a state or
# altitude forged as the drone laptop or the node never reaches floor-view,
# which reads both, and the server's one sent after them does.
test_only_the_server_publishes_node_state_and_altitude() {
  subscribe floor-view fv-forge heimdall/v1/node/+/state heimdall/v1/drone/tello-01/altitude
  publish tello-01 heimdall/v1/node/node-01/state forged-by-laptop
  publish tello-01 heimdall/v1/drone/tello-01/altitude forged-by-laptop
  publish node-01 heimdall/v1/node/node-01/state forged-by-node
  publish server heimdall/v1/node/node-01/state genuine
  receive floor-view fv-forge 1 heimdall/v1/node/+/state heimdall/v1/drone/tello-01/altitude
  assert_output "heimdall/v1/node/node-01/state genuine"
}
