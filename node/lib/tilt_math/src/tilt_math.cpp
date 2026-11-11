// Tilt math for the node: angle between the board's z axis and gravity.
#include "tilt_math.h"

#include <math.h>

float tiltFromVerticalDegrees(float accelX, float accelY, float accelZ) {
  // Gravity's share in the board's own plane (x and y together).
  float sideways = sqrtf(accelX * accelX + accelY * accelY);

  // A zero vector has no direction, so there is no angle to report.
  if (sideways == 0.0f && accelZ == 0.0f) {
    return NAN;
  }

  // atan2 of the sideways part against the z part gives 0 to 180 degrees,
  // and depends only on the ratio, never on the sensor's overall scale.
  float radians = atan2f(sideways, accelZ);
  return radians * 180.0f / static_cast<float>(M_PI);
}
