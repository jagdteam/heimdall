// The reading queue's sender: queue every reading, publish oldest first, mark sent on PUBACK.
#include "reading_sender.h"

#include <Arduino.h>
#include <jws.h>
#include <stdlib.h>
#include <string.h>

// Reads the seq out of a JWS message for the SENT line: decodes the body part and finds `"seq":<n>`.
// Returns 0 when it is not found; the number only goes in a log line.
static uint32_t seqOfMessage(const char* message) {
  const char* start = strchr(message, '.');
  if (start == nullptr) return 0;
  start++;
  char body[kSlotBodyMax + 4];
  size_t n = 0;
  uint32_t acc = 0;
  int bits = 0;
  for (const char* c = start; *c != '\0' && *c != '.' && n < sizeof(body) - 1; c++) {
    int v = (*c >= 'A' && *c <= 'Z') ? *c - 'A'
            : (*c >= 'a' && *c <= 'z') ? *c - 'a' + 26
            : (*c >= '0' && *c <= '9') ? *c - '0' + 52
            : (*c == '-') ? 62
            : (*c == '_') ? 63 : -1;
    if (v < 0) break;
    acc = (acc << 6) | static_cast<uint32_t>(v);
    bits += 6;
    if (bits >= 8) {
      bits -= 8;
      body[n++] = static_cast<char>((acc >> bits) & 0xFF);
    }
  }
  body[n] = '\0';
  const char* at = strstr(body, "\"seq\":");
  return at == nullptr ? 0 : static_cast<uint32_t>(strtoul(at + 6, nullptr, 10));
}

void ReadingSender::begin() {
  storeReady_ = store_.begin();
  if (!storeReady_) return;
  queue_.recover();
  Serial.printf("QUEUE: %lu waiting, %lu damaged skipped\n", (unsigned long)queue_.size(),
                (unsigned long)queue_.damagedAtRecover());
  if (queue_.damagedAtRecover() > 0) {
    Serial.printf("WARNING: skipped %lu damaged slots at boot\n", (unsigned long)queue_.damagedAtRecover());
  }
}

void ReadingSender::queue(const char* body, uint32_t boot, uint32_t seq, const uint8_t sig[64]) {
  if (!storeReady_) {
    Serial.printf("ERROR: reading seq=%lu not queued: no flash store\n", (unsigned long)seq);
    return;
  }
  DropReport dropped;
  PushResult result = queue_.push(body, strlen(body), sig, &dropped);
  if (dropped.count > 0) {
    Serial.printf("WARNING: buffer full, dropped %lu oldest readings (boot=%lu seq %lu..%lu)\n",
                  (unsigned long)dropped.count, (unsigned long)dropped.firstBoot,
                  (unsigned long)dropped.firstSeq, (unsigned long)dropped.lastSeq);
  }
  if (result == PushResult::kBodyTooLong) {
    Serial.printf("ERROR: reading boot=%lu seq=%lu not queued: body is longer than %u bytes\n",
                  (unsigned long)boot, (unsigned long)seq, (unsigned)kSlotBodyMax);
    return;
  }
  if (result == PushResult::kStoreError) {
    Serial.printf("ERROR: reading boot=%lu seq=%lu not queued: flash store error\n", (unsigned long)boot,
                  (unsigned long)seq);
    return;
  }
  Serial.printf("QUEUED: seq=%lu slot=%lu waiting=%lu\n", (unsigned long)seq,
                (unsigned long)store_.lastWrittenSlot(), (unsigned long)queue_.size());
}

void ReadingSender::update(MqttLink& link, uint32_t nowMs) {
  if (!storeReady_) return;
  if (link.takeAcked() && inFlightValid_) {
    inFlightValid_ = false;
    if (!queue_.markSent(inFlightIndex_)) {
      Serial.printf("ERROR: could not mark write index %lu as sent\n", (unsigned long)inFlightIndex_);
    }
  }
  // A slot freed without a PUBACK (outbox drop, 35 s timeout) leaves the reading unsent, so it goes again here.
  if (!link.connected() || link.busy() || queue_.size() == 0) return;
  static char message[kJwsMax];
  size_t len = 0;
  uint32_t index = 0;
  if (!queue_.peek(message, sizeof(message), &len, &index)) return;
  int id = link.publish(message, nowMs);
  if (id < 0) {
    Serial.printf("WARNING: write index %lu not sent: MQTT client refused it\n", (unsigned long)index);
    return;
  }
  inFlightValid_ = true;
  inFlightIndex_ = index;
  Serial.printf("SENT: write=%lu msg=%d\n", (unsigned long)index, id);
}
