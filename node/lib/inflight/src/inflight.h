// Tracks the one MQTT publish in flight, free of Arduino code so it is tested on the host.
#ifndef INFLIGHT_H
#define INFLIGHT_H

#include <stdint.h>

// How long a publish may wait for its ack before the slot is freed, in ms.
const uint32_t kInFlightTimeoutMs = 30000;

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
