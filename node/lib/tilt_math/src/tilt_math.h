// Tilt, jolt and tamper math for the node, kept free of Arduino code so it is unit tested on the host.
#ifndef TILT_MATH_H
#define TILT_MATH_H

// Tilt beyond this many degrees from the reference at arming counts as tamper.
// The MPU-6050 noise is well under 1 degree, so 5 catches any pick-up without false alarms.
const float kTamperTiltDegrees = 5.0f;

// A jolt beyond this many g (relative to the reference at arming) counts as tamper.
const float kTamperJoltG = 0.5f;

// Returns the angle in degrees between two vectors (0 same direction, 180 opposite).
// Uses only direction, so the sensor scale (about 0.84 g at rest on our board) does not matter.
// Returns NAN when either vector is the zero vector.
float angleBetweenDegrees(float ax, float ay, float az, float bx, float by, float bz);

// Returns how far the size of the reading (ax, ay, az) is from refMagnitude, as a fraction
// of refMagnitude: | |a| - ref | / ref. Scale-free, so it works with a sensor that reads low.
// Returns NAN when refMagnitude is 0 or less.
float joltG(float ax, float ay, float az, float refMagnitude);

// Returns true when the tilt is over kTamperTiltDegrees or the jolt over kTamperJoltG.
// Exactly at a threshold is not tamper. A NAN value never trips its own check.
bool isTampered(float angleDeg, float joltG);

#endif
