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

// Verifies the ack, prints "ACK: boot=.. seq=.. state=.." or why it was refused, and keeps a good one.
void RefStatus::offer(const char* msg, size_t len, uint32_t myBoot) {
  ParsedAck ack;
  AckVerdict v = verifyAck(msg, len, kServerKeyXy, &ack);
  if (v != AckVerdict::Ok) {
    Serial.printf("WARNING: ack refused: %s\n", refusalText(v));
    return;
  }
  if (strcmp(ack.node, kNodeId) != 0) {
    Serial.printf("WARNING: ack refused: for %s, not %s\n", ack.node, kNodeId);
    return;
  }
  Serial.printf("ACK: boot=%lu seq=%lu state=%s\n", (unsigned long)ack.boot, (unsigned long)ack.seq, ack.state);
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
