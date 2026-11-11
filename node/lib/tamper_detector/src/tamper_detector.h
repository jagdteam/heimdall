// Decides when a stream of tilt and jolt samples counts as tamper, free of Arduino code.
#ifndef TAMPER_DETECTOR_H
#define TAMPER_DETECTOR_H

#include <tilt_math.h>

// A tilt over the limit must last this many samples in a row (0.5 s at one sample per 20 ms).
// Pressing the button shakes the board, and a single sample can read a large tilt.
const int kTiltHoldSamples = 25;

// Applies the tamper limits sample by sample: a jolt trips at once, a tilt only when it lasts.
class TamperDetector {
 public:
  // Forgets the tilt count, as after arming.
  void reset() { overCount_ = 0; }

  // Feeds one sample (angle from the reference in degrees, jolt as a fraction of the reference).
  // Returns true when tamper should trip: the jolt is over kTamperJoltG, or the angle has been
  // over kTamperTiltDegrees for kTiltHoldSamples samples in a row. A sample at or under the
  // angle limit, or a NAN angle, restarts the count. A NAN jolt never trips.
  bool update(float angleDeg, float joltG);

 private:
  int overCount_ = 0;  // consecutive samples with the angle over the limit
};

#endif
