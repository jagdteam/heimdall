// The MPU-6050 on the node: how far the board is tilted.
#include "tilt_sensor.h"

#include <tilt_math.h>

TiltSensor::TiltSensor(TwoWire& bus) : bus_(bus) {}

bool TiltSensor::begin() {
  if (!mpu_.begin(kI2cAddress, &bus_)) {
    return false;
  }
  // The node only sits still or gets bumped, so the smallest range (+-2 g)
  // gives the finest steps.
  mpu_.setAccelerometerRange(MPU6050_RANGE_2_G);
  return true;
}

float TiltSensor::readTiltDegrees() {
  sensors_event_t accel;
  sensors_event_t gyro;
  sensors_event_t temperature;
  mpu_.getEvent(&accel, &gyro, &temperature);  // the library fills all three at once
  return tiltFromVerticalDegrees(accel.acceleration.x, accel.acceleration.y,
                                 accel.acceleration.z);
}
