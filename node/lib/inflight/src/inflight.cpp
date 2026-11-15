// The one-in-flight slot for MQTT publishes.
#include "inflight.h"

bool InFlight::busy() const { return busy_; }

void InFlight::start(int msgId, uint32_t nowMs) {
  busy_ = true;
  msgId_ = msgId;
  startMs_ = nowMs;
}

bool InFlight::acked(int msgId) {
  if (!busy_ || msgId != msgId_) {
    return false;
  }
  busy_ = false;
  return true;
}

bool InFlight::dropped(int msgId) { return acked(msgId); }

bool InFlight::timedOut(uint32_t nowMs) {
  if (!busy_ || nowMs - startMs_ < kInFlightTimeoutMs) {
    return false;
  }
  busy_ = false;
  return true;
}
