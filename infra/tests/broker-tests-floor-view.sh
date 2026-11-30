#!/usr/bin/env bash
# The floor-view part of the broker tests in test-broker.sh, sourced by it
# after broker-helpers.sh and broker-tests-start.sh: the floor display's login
# may read each node's state and the drone's altitude, and nothing else, and
# may publish nothing. Its password gets the same start-up checks as the others.
#
# Defines test_ functions only; test-broker.sh starts the test broker and runs
# them in name order, whichever file defines them.

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# $status and $ran are set here and read by the helpers, and $OUT, $CERTS,
# $SERVER_PW, $FLOOR_VIEW_PW, and $TEST_ROOT are set elsewhere (SC2034:
# "appears unused", SC2154: "referenced but not assigned").
# shellcheck disable=SC2329,SC2034,SC2154

# Publishes one message as floor-view over MQTT 5 at QoS 1 and writes the
# broker's answer to the file $OUT; 135 in the PUBACK means not authorized.
floor_view_publish() {
  ran="publish as floor-view to $1 over MQTT 5"
  client mosquitto_pub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -u floor-view -P "$FLOOR_VIEW_PW" -V 5 -q 1 -d -t "$1" -m from-floor-view > "$OUT" 2>&1
  status=$?
}

# floor-view receives each node's state and the drone's altitude. The server
# may publish both on the test broker only (write_test_acl in broker-helpers.sh).
test_floor_view_reads_node_state_and_drone_altitude() {
  subscribe floor-view fv-feed heimdall/v1/node/+/state heimdall/v1/drone/tello-01/altitude
  publish server heimdall/v1/node/node-01/state state-1
  publish server heimdall/v1/drone/tello-01/altitude altitude-1
  receive floor-view fv-feed 2 heimdall/v1/node/+/state heimdall/v1/drone/tello-01/altitude
  assert_output "heimdall/v1/node/node-01/state state-1" \
    "heimdall/v1/drone/tello-01/altitude altitude-1"
}

# Nothing else reaches floor-view, even subscribed to everything: not readings,
# acks, drone states, or another drone's altitude. The node state sent last
# arrives, so the others were dropped, not late.
test_floor_view_receives_nothing_else() {
  subscribe floor-view fv-other '#'
  publish node-01 heimdall/v1/node/node-01/reading reading-for-fv
  publish server heimdall/v1/node/node-01/ack ack-for-fv
  publish tello-01 heimdall/v1/drone/tello-01/state drone-state-for-fv
  publish server heimdall/v1/drone/tello-02/altitude other-drone-for-fv
  publish server heimdall/v1/node/node-01/state state-2
  receive floor-view fv-other 1 '#'
  assert_output "heimdall/v1/node/node-01/state state-2"
}

# floor-view may publish nothing: the broker answers not authorized on its
# own read topics and on every topic another login uses.
test_floor_view_may_not_publish_anywhere() {
  local topic
  for topic in heimdall/v1/node/node-01/state heimdall/v1/drone/tello-01/altitude \
    heimdall/v1/node/node-01/reading heimdall/v1/node/node-01/ack \
    heimdall/v1/drone/tello-01/state heimdall/v1/floor-view/anything; do
    floor_view_publish "$topic"
    assert_output_has "PUBACK (Mid: 1, RC:135)"
  done
}

# A reading forged as floor-view never reaches the server, and the node's
# next one does, so the refused one was dropped, not late.
test_floor_view_cannot_publish_readings() {
  subscribe server srv-fv-forge heimdall/v1/node/+/reading
  publish floor-view heimdall/v1/node/node-01/reading forged
  publish node-01 heimdall/v1/node/node-01/reading genuine
  receive server srv-fv-forge 1 heimdall/v1/node/+/reading
  assert_output "heimdall/v1/node/node-01/reading genuine"
}

# A set floor-view password gets the same checks as the others: the
# .env.example placeholder stops the broker at start.
test_floor_view_placeholder_password_stops_the_broker_at_start() {
  local bad_env="$TEST_ROOT/floor-view-placeholder.env" FLOOR_VIEW_PW=change-me
  write_env_file "$SERVER_PW" "$bad_env"
  ran="start with MQTT_FLOOR_VIEW_PASSWORD=change-me"
  start_bad_broker "$bad_env" "$CERTS"
  assert_failed
  assert_output_has "MQTT_FLOOR_VIEW_PASSWORD is empty or still change-me"
}

# A floor-view password shorter than 8 characters stops the broker at start.
test_floor_view_short_password_stops_the_broker_at_start() {
  local bad_env="$TEST_ROOT/floor-view-short.env" FLOOR_VIEW_PW=abc1234
  write_env_file "$SERVER_PW" "$bad_env"
  ran="start with a 7-character MQTT_FLOOR_VIEW_PASSWORD"
  start_bad_broker "$bad_env" "$CERTS"
  assert_failed
  assert_output_has "MQTT_FLOOR_VIEW_PASSWORD is shorter than 8 characters"
}
