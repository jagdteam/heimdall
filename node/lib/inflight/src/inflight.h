// Tracks the one MQTT publish in flight, free of Arduino code so it is tested on the host.
#ifndef INFLIGHT_H
#define INFLIGHT_H

#include <stdint.h>

// How long a publish may wait for its ack before the slot is freed, in ms. It must stay longer
// than esp-mqtt's own outbox expiry (30 s, OUTBOX_EXPIRED_TIMEOUT_MS in arduino-esp32 2.0.17):
// esp-mqtt sends new messages before resends, so freeing the slot first could let a late resend
// of reading N land after N+1 and be dropped as a replay. Its "message deleted" event is off in
// that build (CONFIG_MQTT_REPORT_DELETED_MESSAGES unset), so this timeout is what frees the slot.
const uint32_t kInFlightTimeoutMs = 35000;

// One slot: at most one publish waits for its ack at a time.
class InFlight {
 public:
  // True while a publish is waiting for its ack.
  bool busy() const;

  // Takes the slot for message msgId, started at nowMs.
  void start(int msgId, uint32_t nowMs);

  // Frees the slot and returns true only when msgId is the one in flight.
  bool acked(int msgId);

  // Frees the slot and returns true only when msgId is the one in flight (the outbox dropped it).
  bool dropped(int msgId);

  // Frees the slot and returns true when busy and kInFlightTimeoutMs have passed since start.
  // Safe when millis() wraps past 0xFFFFFFFF.
  bool timedOut(uint32_t nowMs);

 private:
  bool busy_ = false;
  int msgId_ = 0;
  uint32_t startMs_ = 0;
};

#endif
