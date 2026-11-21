// The node's MQTT connection to the broker over TLS, using ESP-IDF's esp-mqtt.
#ifndef MQTT_LINK_H
#define MQTT_LINK_H

#include <inflight.h>
#include <stddef.h>
#include <stdint.h>

static const size_t kAckMessageMax = 300;  // the longest ack kept; the schema's example is 186 chars

// Publishes readings at QoS 1 with at most one waiting for its PUBACK, and receives the node's
// own acks on heimdall/v1/node/node-01/ack (subscribed at QoS 0 on every connect, the only
// topic it subscribes to). esp-mqtt runs in its
// own FreeRTOS task, so no call here waits on the network: the event handler only records
// what happened, and poll() reports it from the loop task.
class MqttLink {
 public:
  // Builds the client from include/secrets.h (host, port, login) and include/broker_ca.h.
  // Prints an ERROR and stays off when the CA or the broker host is missing: the node never
  // connects without checking the broker's certificate.
  void begin();

  // Starts the client the first time Wi-Fi is up (esp-mqtt reconnects on its own after that),
  // prints "MQTT: connected" and "MQTT: lost" once per change, prints broker errors, and frees
  // the in-flight slot on PUBACK ("PUBACK: msg=<id>"), outbox drop, or 35 s timeout. Cheap;
  // call it every loop pass.
  void poll(bool wifiUp, uint32_t nowMs);

  // True while the broker connection is up.
  bool connected() const;

  // True while a reading waits for its PUBACK.
  bool busy() const;

  // True once after the broker's PUBACK for the reading in flight; the caller then marks it sent.
  bool takeAcked();

  // Queues body on heimdall/v1/node/node-01/reading at QoS 1 and takes the in-flight slot.
  // Returns the message id, or -1 when esp-mqtt refused it. Returns at once.
  int publish(const char* body, uint32_t nowMs);

  // Copies the newest ack that arrived since the last call into `out` plus a NUL and returns its
  // length, or 0 when none arrived. An ack that does not fit, or comes in pieces, is dropped
  // with a WARNING. Nothing here is trusted: the caller checks the signature.
  size_t takeAck(char* out, size_t outSize);

 private:
  bool enabled_ = false;  // false when the CA or host is missing
  bool started_ = false;  // true once esp_mqtt_client_start has run
  bool connectedPrinted_ = false;
  bool acked_ = false;  // set by poll() on a PUBACK, cleared by takeAcked()
  InFlight inFlight_;
};

#endif
