// The arming sequence and tamper rules of the node.
#include "arm_sequence.h"

#include <math.h>
#include <tilt_math.h>

void ArmSequence::load(const ArmRecord& saved) {
  record_ = saved;
  phase_ = ArmPhase::Idle;
  failedRun_ = 0;
  detector_.reset();
  bootAverager_.reset();
}

void ArmSequence::addBootSample(bool ok, float x, float y, float z) {
  if (ok) {
    bootAverager_.add(x, y, z);
  }
}

ArmEvent ArmSequence::finishBootCheck() {
  if (!record_.armed || record_.tamper) {
    return ArmEvent::None;
  }
  float x, y, z;
  if (!bootAverager_.mean(x, y, z)) {
    return ArmEvent::BootCheckSkipped;
  }
  // Only the angle is checked at boot; a mean has no jolt to measure (NAN is ignored).
  float angle = angleFromReference(x, y, z);
  if (!isTampered(angle, NAN)) {
    return ArmEvent::None;
  }
  record_.tamper = true;
  lastAngleDeg_ = angle;
  lastJoltG_ = NAN;
  return ArmEvent::Tampered;
}

ArmEvent ArmSequence::onButton(ButtonEvent e, uint32_t nowMs) {
  if (e == ButtonEvent::ShortPress && phase_ == ArmPhase::Idle) {
    phase_ = ArmPhase::Settling;
    phaseStartMs_ = nowMs;
    armCalls_ = 0;
    averager_.reset();
    return ArmEvent::ArmingStarted;
  }
  if (e == ButtonEvent::LongHold) {
    phase_ = ArmPhase::Idle;
    record_.armed = false;
    record_.tamper = false;
    failedRun_ = 0;
    detector_.reset();
    return ArmEvent::Disarmed;
  }
  return ArmEvent::None;
}

ArmEvent ArmSequence::onSample(bool ok, float x, float y, float z, bool buttonDown,
                               uint32_t nowMs) {
  if (phase_ == ArmPhase::Settling) {
    stepSettling(nowMs);
    return ArmEvent::None;
  }
  if (phase_ == ArmPhase::Averaging) {
    return stepAveraging(ok, x, y, z);
  }
  // Idle: a press shakes the board and ends in a re-arm or a disarm anyway, so skip the sample.
  if (buttonDown || !record_.armed || record_.tamper) {
    return ArmEvent::None;
  }
  return checkTamper(ok, x, y, z);
}

void ArmSequence::stepSettling(uint32_t nowMs) {
  if (nowMs - phaseStartMs_ >= kArmSettleMs) {
    phase_ = ArmPhase::Averaging;
  }
}

ArmEvent ArmSequence::stepAveraging(bool ok, float x, float y, float z) {
  if (ok) {
    averager_.add(x, y, z);
  }
  if (++armCalls_ < kArmAverageSamples) {
    return ArmEvent::None;
  }
  phase_ = ArmPhase::Idle;
  float mx, my, mz;
  if (!averager_.mean(mx, my, mz)) {
    return ArmEvent::ArmFailed;  // the old record is kept
  }
  bool wasArmed = record_.armed;
  record_.armed = true;
  record_.tamper = false;
  record_.refX = mx;
  record_.refY = my;
  record_.refZ = mz;
  failedRun_ = 0;
  detector_.reset();
  return wasArmed ? ArmEvent::Rearmed : ArmEvent::Armed;
}

ArmEvent ArmSequence::checkTamper(bool ok, float x, float y, float z) {
  if (!ok) {
    if (++failedRun_ < kSensorLostSamples) {
      return ArmEvent::None;
    }
    record_.tamper = true;
    lastAngleDeg_ = NAN;
    lastJoltG_ = NAN;
    return ArmEvent::SensorLost;
  }
  failedRun_ = 0;
  float angle = angleFromReference(x, y, z);
  float jolt = joltFromReference(x, y, z);
  if (!detector_.update(angle, jolt)) {
    return ArmEvent::None;
  }
  record_.tamper = true;
  lastAngleDeg_ = angle;
  lastJoltG_ = jolt;
  return ArmEvent::Tampered;
}

float ArmSequence::angleFromReference(float x, float y, float z) const {
  return angleBetweenDegrees(x, y, z, record_.refX, record_.refY, record_.refZ);
}

float ArmSequence::joltFromReference(float x, float y, float z) const {
  float magnitude = sqrtf(record_.refX * record_.refX + record_.refY * record_.refY +
                          record_.refZ * record_.refZ);
  return joltG(x, y, z, magnitude);
}
