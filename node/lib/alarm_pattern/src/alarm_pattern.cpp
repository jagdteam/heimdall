#include "alarm_pattern.h"

// Begins the 30 s of beeps at nowMs.
void AlarmPattern::start(uint32_t nowMs) {
  running_ = true;
  startMs_ = nowMs;
}

// Silences the pattern at once.
void AlarmPattern::stop() { running_ = false; }

// True during the first kBeepOnMs of each kBeepOnMs + kBeepOffMs slot, for kAlarmBeeps slots.
// The unsigned subtraction keeps the elapsed time right when millis() wraps, and the pattern stops
// itself once the beeps are done.
bool AlarmPattern::toneOn(uint32_t nowMs) {
  if (!running_) {
    return false;
  }
  uint32_t elapsed = nowMs - startMs_;
  uint32_t slot = kBeepOnMs + kBeepOffMs;
  if (elapsed >= slot * kAlarmBeeps) {
    running_ = false;
    return false;
  }
  return elapsed % slot < kBeepOnMs;
}
