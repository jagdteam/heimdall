// Tilt, jolt and tamper math for the node.
#include "tilt_math.h"

#include <math.h>

float angleBetweenDegrees(float ax, float ay, float az, float bx, float by, float bz) {
  float lengthA = sqrtf(ax * ax + ay * ay + az * az);
  float lengthB = sqrtf(bx * bx + by * by + bz * bz);

  // A zero vector has no direction, so there is no angle to report.
  if (lengthA == 0.0f || lengthB == 0.0f) {
    return NAN;
  }

  // Cosine of the angle is the dot product over the two lengths. Rounding can push
  // it just outside [-1, 1], where acosf would return NAN, so clamp it first.
  float cosine = (ax * bx + ay * by + az * bz) / (lengthA * lengthB);
  cosine = fminf(1.0f, fmaxf(-1.0f, cosine));
  return acosf(cosine) * 180.0f / static_cast<float>(M_PI);
}

float joltG(float ax, float ay, float az, float refMagnitude) {
  if (refMagnitude <= 0.0f) {
    return NAN;
  }
  float magnitude = sqrtf(ax * ax + ay * ay + az * az);
  return fabsf(magnitude - refMagnitude) / refMagnitude;
}

bool isTampered(float angleDeg, float joltG) {
  // Comparisons with NAN are false, so an unknown value cannot trip its own check.
  return angleDeg > kTamperTiltDegrees || joltG > kTamperJoltG;
}
