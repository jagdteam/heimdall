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

# Subscribes as floor-view over MQTT 5 to each topic given, then leaves, and
# writes the broker's answer to the file $OUT: one reason code per topic,
# 1 for granted at QoS 1 and 135 for not authorized.
floor_view_subscribe_codes() {
  local topic topics=()
  for topic in "$@"; do topics+=(-t "$topic"); done
  ran="subscribe as floor-view over MQTT 5 to $*"
  client mosquitto_sub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -u floor-view -P "$FLOOR_VIEW_PW" -V 5 -q 1 -d -E "${topics[@]}" 2>&1 |
    sed -n 's/^Subscribed (mid: [0-9]*): //p' > "$OUT"
  status=${PIPESTATUS[0]}
}

# Publishes one message as floor-view over MQTT 5 at QoS 1 and writes the
# broker's answer to the file $OUT; 135 in the PUBACK means not authorized.
floor_view_publish() {
  ran="publish as floor-view to $1 over MQTT 5"
  client mosquitto_pub -h mosquitto -p 8883 --cafile /certs/ca.crt \
    -u floor-view -P "$FLOOR_VIEW_PW" -V 5 -q 1 -d -t "$1" -m from-floor-view > "$OUT" 2>&1
  status=$?
}

# floor-view may read each node's state and the drone's altitude. No login
# publishes those yet (the server's rules for them come with its code), so the
# proof is the broker granting both subscriptions.
test_floor_view_may_read_node_state_and_drone_altitude() {
  floor_view_subscribe_codes heimdall/v1/node/+/state heimdall/v1/drone/tello-01/altitude
  assert_status 0
  assert_output "1, 1"
}

# floor-view may not read readings, acks, drone states, another drone's
# altitude, or everything at once: the broker refuses each subscription.
test_floor_view_may_not_read_other_topics() {
  floor_view_subscribe_codes heimdall/v1/node/+/reading heimdall/v1/node/+/ack \
    heimdall/v1/drone/+/state heimdall/v1/drone/tello-02/altitude '#'
  assert_output "135, 135, 135, 135, 135"
}

# Readings and acks published by their own logins never reach floor-view,
# even with it subscribed to them.
test_floor_view_receives_no_readings_or_acks() {
  subscribe floor-view fv-other heimdall/v1/node/+/reading heimdall/v1/node/+/ack
  publish node-01 heimdall/v1/node/node-01/reading reading-for-fv
  publish server heimdall/v1/node/node-01/ack ack-for-fv
  receive floor-view fv-other 0 heimdall/v1/node/+/reading heimdall/v1/node/+/ack
  assert_output ""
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
