// Decides when a stream of tilt and jolt samples counts as tamper.
#include "tamper_detector.h"

bool TamperDetector::update(float angleDeg, float joltG) {
  // Comparisons with NAN are false, so an unknown value cannot trip, and a NAN angle restarts the count.
  overCount_ = (angleDeg > kTamperTiltDegrees) ? overCount_ + 1 : 0;
  return joltG > kTamperJoltG || overCount_ >= kTiltHoldSamples;
}
