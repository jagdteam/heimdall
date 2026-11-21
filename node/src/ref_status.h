// REF OK on the node: checks each ack from the server against keys/server.pub and drives the green LED (D15).
#ifndef REF_STATUS_H
#define REF_STATUS_H

#include <ref_tracker.h>
#include <stdint.h>

#include "mqtt_link.h"

// The green LED is on only while the newest valid ack is for node-01, this boot, a seq at most 2 behind the
// current one, and state ok (docs/data-schema.md, "Ack"). Acks that fail the signature or layout are
// printed and dropped; nothing else from the broker is acted on.
class RefStatus {
 public:
  // Sets the green LED pin as an output, off. Call once in setup.
  void begin();

  // Takes any new ack from `mqtt`, checks and keeps it, then sets the green LED for this boot and the seq of
  // the last reading taken. Returns true when the REF line changed, so the OLED can redraw. Call every loop.
  bool update(MqttLink& mqtt, uint32_t myBoot, uint32_t mySeq);

  // The REF line for the OLED: "REF OK", the server's state in capitals, or "NO ACK".
  const char* line() const;

 private:
  // Checks one ack message and keeps it if its signature and layout are good and it is for this boot;
  // prints the outcome.
  void offer(const char* msg, size_t len, uint32_t myBoot);

  RefTracker tracker_;
  char line_[kRefWordMax] = "NO ACK";
  bool ledOn_ = false;
};

#endif
