// REF OK from the server's signed acks (see ref_status.h).
#include "ref_status.h"

#include <Arduino.h>
#include <ack_verify.h>
#include <string.h>

#include "pins.h"
#include "server_key.h"

static const char* kNodeId = "node-01";

// Names a refused ack's verdict for the serial line.
static const char* refusalText(AckVerdict v) {
  return v == AckVerdict::BadSignature ? "signature does not match keys/server.pub" : "not a well-formed ack";
}

// Sets the green LED pin as an output, off.
void RefStatus::begin() {
  pinMode(PIN_LED_GREEN, OUTPUT);
  digitalWrite(PIN_LED_GREEN, LOW);
}

// Verifies the ack, prints "ACK: boot=.. seq=.. state=.. verify_ms=.." or why it was refused, and keeps a
// good one. verify_ms is how long micro-ecc took: it runs on the loop task, so it delays tamper sampling.
void RefStatus::offer(const char* msg, size_t len, uint32_t myBoot) {
  ParsedAck ack;
  uint32_t start = millis();
  AckVerdict v = verifyAck(msg, len, kServerKeyXy, &ack);
  unsigned long verifyMs = millis() - start;
  if (v != AckVerdict::Ok) {
    Serial.printf("WARNING: ack refused: %s (verify_ms=%lu)\n", refusalText(v), verifyMs);
    return;
  }
  if (strcmp(ack.node, kNodeId) != 0) {
    Serial.printf("WARNING: ack refused: for %s, not %s\n", ack.node, kNodeId);
    return;
  }
  Serial.printf("ACK: boot=%lu seq=%lu state=%s verify_ms=%lu\n", (unsigned long)ack.boot,
                (unsigned long)ack.seq, ack.state, verifyMs);
  tracker_.keep(ack, myBoot);
}

// Takes a new ack if one came, then recomputes the LED and the REF line; prints each change of the line.
bool RefStatus::update(MqttLink& mqtt, uint32_t myBoot, uint32_t mySeq) {
  char msg[kAckMessageMax];
  size_t len = mqtt.takeAck(msg, sizeof(msg));
  if (len > 0) offer(msg, len, myBoot);
  bool on = tracker_.refOk(kNodeId, myBoot, mySeq);
  if (on != ledOn_) {
    ledOn_ = on;
    digitalWrite(PIN_LED_GREEN, on ? HIGH : LOW);
  }
  char line[kRefWordMax];
  tracker_.refLine(kNodeId, myBoot, mySeq, line);
  if (strcmp(line, line_) == 0) return false;
  strcpy(line_, line);
  Serial.printf("REF: %s\n", line_);
  return true;
}

// The REF line for the OLED.
const char* RefStatus::line() const { return line_; }
