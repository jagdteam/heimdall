// The tamper alarm's beep timing, free of Arduino code so it is tested on the host.
#ifndef ALARM_PATTERN_H
#define ALARM_PATTERN_H

#include <stdint.h>

static const int kAlarmBeeps = 75;          // beeps sounded when tamper trips (30 s), then quiet
static const uint32_t kBeepOnMs = 200;      // how long each beep sounds
static const uint32_t kBeepOffMs = 200;     // the quiet gap after each beep (75 beeps take 30 s)

// Says when the buzzer should sound: 30 s of 200 ms beeps with 200 ms gaps, from start().
class AlarmPattern {
 public:
  // Begins the 30 s of beeps at nowMs (millis()). Calling it again restarts them.
  void start(uint32_t nowMs);

  // Silences the pattern at once.
  void stop();

  // True while a beep should sound at nowMs. Safe across the millis() wrap.
  bool toneOn(uint32_t nowMs) const;

 private:
  bool running_ = false;
  uint32_t startMs_ = 0;
};

#endif
