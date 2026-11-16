// The MPU-6050 on the node: which way gravity points.
#include "tilt_sensor.h"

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

bool TiltSensor::readAcceleration(float& x, float& y, float& z) {
  sensors_event_t accel;
  sensors_event_t gyro;
  sensors_event_t temperature;
  mpu_.getEvent(&accel, &gyro, &temperature);  // the library fills all three at once
  x = accel.acceleration.x;
  y = accel.acceleration.y;
  z = accel.acceleration.z;
  return x != 0.0f || y != 0.0f || z != 0.0f;
}

// Takes the one wrong read that follows an ATECC608A command, so the tamper check never sees it.
void TiltSensor::discardSample() {
  float x, y, z;
  (void)readAcceleration(x, y, z);
}
