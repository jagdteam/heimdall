// The MPU-6050 on the node: how far the board is tilted.
#ifndef TILT_SENSOR_H
#define TILT_SENSOR_H

#include <Adafruit_MPU6050.h>
#include <Wire.h>

// Wraps the MPU-6050 at I2C address 0x68 and turns its accelerometer into a tilt angle.
class TiltSensor {
 public:
  // Takes the I2C bus the sensor sits on; Wire.begin() must already have run.
  explicit TiltSensor(TwoWire& bus);

  // Finds the sensor and sets its range. Returns false if it does not answer.
  bool begin();

  // Degrees between the board's z axis and gravity: 0 flat, 90 on its edge.
  // NAN if the accelerometer gave no usable reading.
  float readTiltDegrees();

 private:
  static const uint8_t kI2cAddress = 0x68;  // AD0 tied to ground on our board
  TwoWire& bus_;
  Adafruit_MPU6050 mpu_;
};

#endif
