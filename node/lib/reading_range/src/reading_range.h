// Range checks for sensor values, free of Arduino code so they are tested on the host.
#ifndef READING_RANGE_H
#define READING_RANGE_H

// What the BMP280 can measure, from its Bosch datasheet (operating range).
// A value outside these is a sensor fault, such as a sensor that dropped off the I2C bus.
static const float kBmp280MinHpa = 300.0f;
static const float kBmp280MaxHpa = 1100.0f;
static const float kBmp280MinC = -40.0f;
static const float kBmp280MaxC = 85.0f;

// Returns `value` when it lies within [minValue, maxValue], or NAN when it is outside,
// NAN, or infinite, so a faulty reading shows as unknown instead of a made-up number.
float rangeCheckedValue(float value, float minValue, float maxValue);

#endif
