// Tilt math for the node, kept free of Arduino code so it is unit tested on the host.
#ifndef TILT_MATH_H
#define TILT_MATH_H

// Returns the angle in degrees between the board's z axis and gravity, from one
// accelerometer reading (any unit, as long as all three axes share it).
// 0 means the board lies flat, 90 means it stands on its edge.
// Uses only the ratio between the axes, so the MPU-6050's low scale (about 0.84 g
// at rest on our board) does not change the angle.
// Returns NAN when all three axes are 0, which means no usable reading.
float tiltFromVerticalDegrees(float accelX, float accelY, float accelZ);

#endif
