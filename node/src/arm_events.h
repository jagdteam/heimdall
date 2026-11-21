// What the node does with each arm event: print it, save the arm record to flash, and ask for the screen
// to follow. Moved out of main.cpp unchanged in behavior, to keep that file under 300 lines.
#ifndef ARM_EVENTS_H
#define ARM_EVENTS_H

#include <arm_sequence.h>
#include <stdint.h>

#include "arm_state.h"
#include "tilt_sensor.h"

static const uint32_t kSampleIntervalMs = 20;  // accelerometer sample for arming and tamper

// Ties the arming sequence to flash and to the serial lines.
class ArmEvents {
 public:
  // Keeps the sequence, the flash store and the accelerometer the events act on.
  ArmEvents(ArmSequence& sequence, ArmState& state, TiltSensor& tilt);

  // Loads the saved arm state into the sequence. If flash cannot be opened or read, says why and fails
  // closed: disarmed with tamper set, so the node shows the fault until it is re-armed.
  void load();

  // At boot, an armed node checks whether it was moved while it was off. It compares the mean of 25 samples
  // (20 ms apart, so one noisy sample cannot trip it) with the saved reference.
  void checkAtBoot();

  // Prints what an event means, and saves the record when the event changed it.
  void announce(ArmEvent event);

  // True once after any event that should show a reading at once, so the serial line and the OLED follow.
  bool takeShowNow();

 private:
  // Saves the arm record to flash. If that fails, says so and keeps tamper set in RAM too, so the node fails
  // closed instead of carrying on as if the state were safe.
  void saveRecord();

  ArmSequence& sequence_;
  ArmState& state_;
  TiltSensor& tilt_;
  bool showNow_ = false;
};

#endif
