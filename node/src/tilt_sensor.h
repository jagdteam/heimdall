// The MPU-6050 on the node: which way gravity points.
#ifndef TILT_SENSOR_H
#define TILT_SENSOR_H

#include <Adafruit_MPU6050.h>
#include <Wire.h>

// Wraps the MPU-6050 at I2C address 0x68 and returns its raw accelerometer reading.
class TiltSensor {
 public:
  // Takes the I2C bus the sensor sits on; Wire.begin() must already have run.
  explicit TiltSensor(TwoWire& bus);

  // Finds the sensor and sets its range. Returns false if it does not answer.
  bool begin();

  // Reads the acceleration in m/s^2 into x, y and z. Returns false if the reading is
  // all zero, which means no usable reading.
  bool readAcceleration(float& x, float& y, float& z);

 private:
  static const uint8_t kI2cAddress = 0x68;  // AD0 tied to ground on our board
  TwoWire& bus_;
  Adafruit_MPU6050 mpu_;
};

#endif
