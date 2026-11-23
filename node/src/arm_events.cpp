// Arm events: serial lines, flash saves and screen refreshes (see arm_events.h).
#include "arm_events.h"

#include <Arduino.h>

// Keeps references to the objects main.cpp owns.
ArmEvents::ArmEvents(ArmSequence& sequence, ArmState& state, TiltSensor& tilt)
    : sequence_(sequence), state_(state), tilt_(tilt) {}

// Saves the record; a failed save sets tamper in RAM so the node fails closed.
void ArmEvents::saveRecord() {
  if (!state_.save(sequence_.record())) {
    Serial.println("ERROR: could not save arm state to flash");
    sequence_.markTamper();
  }
  showNow_ = true;
}

// Prints the event's line and saves the record for the events that change it.
void ArmEvents::announce(ArmEvent event) {
  switch (event) {
    case ArmEvent::None:
      return;
    case ArmEvent::ArmingStarted:
      Serial.println("ARMING");
      showNow_ = true;
      return;
    case ArmEvent::ArmFailed:
      Serial.println("WARNING: MPU-6050 gave no reading; cannot arm");
      showNow_ = true;
      return;
    case ArmEvent::BootCheckSkipped:
      Serial.println("WARNING: MPU-6050 gave no reading; boot tamper check skipped");
      return;
    case ArmEvent::Armed:
      Serial.println("ARMED");
      break;
    case ArmEvent::Rearmed:
      Serial.println("REARMED");
      break;
    case ArmEvent::Disarmed:
      Serial.println("DISARMED");
      break;
    case ArmEvent::Tampered:
      Serial.printf("TAMPER: tilt or jolt over the limit (angle %.1f deg, jolt %.2f g)\n",
                    sequence_.lastAngleDeg(), sequence_.lastJoltG());
      break;
    case ArmEvent::SensorLost:
      Serial.printf("TAMPER: MPU-6050 lost (%d failed reads in a row)\n", kSensorLostSamples);
      break;
  }
  saveRecord();
}

// Loads the record, or starts disarmed with tamper set when flash fails.
void ArmEvents::load() {
  ArmRecord record;
  bool ok = state_.begin();
  if (!ok) {
    Serial.println("ERROR: could not open flash storage; arm state unknown, tamper set");
  } else if (!state_.load(record)) {
    Serial.println("ERROR: saved arm state is unreadable; tamper set");
    ok = false;
  }
  if (!ok) {
    record = ArmRecord();
    record.tamper = true;
  }
  sequence_.load(record);
}

// Averages 25 samples against the saved reference and reports a move made while the node was off.
void ArmEvents::checkAtBoot() {
  for (int i = 0; i < kArmAverageSamples; ++i) {
    float x = 0, y = 0, z = 0;
    bool ok = tilt_.readAcceleration(x, y, z);
    sequence_.addBootSample(ok, x, y, z);
    delay(kSampleIntervalMs);
  }
  ArmEvent event = sequence_.finishBootCheck();
  if (event == ArmEvent::Tampered) {
    Serial.printf("TAMPER: moved while the node was off (angle %.1f deg, jolt %.2f g)\n",
                  sequence_.lastAngleDeg(), sequence_.lastJoltG());
    saveRecord();
  } else {
    announce(event);
  }
}

// Hands out the show-now request once.
bool ArmEvents::takeShowNow() {
  bool show = showNow_;
  showNow_ = false;
  return show;
}
