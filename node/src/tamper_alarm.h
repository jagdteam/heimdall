// The tamper alarm: the orange LED stays on while tamper is true, and the buzzer beeps for 30 s
// when tamper trips.
#ifndef TAMPER_ALARM_H
#define TAMPER_ALARM_H

#include <stdint.h>

// Drives the orange LED and the passive buzzer from the tamper flag.
class TamperAlarm {
 public:
  // Sets the LED pin as an output, off. Call once in setup.
  void begin();

  // Feeds the current tamper flag and millis(). Call every loop. The first call after boot only
  // sets the LED, so a tamper saved before a reboot does not beep again.
  void update(bool tamper, uint32_t nowMs);
};

#endif
