// The BMP280 on the node: air pressure and temperature.
#ifndef PRESSURE_SENSOR_H
#define PRESSURE_SENSOR_H

#include <Adafruit_BMP280.h>
#include <Wire.h>

// One pressure and temperature reading.
struct PressureReading {
  float pressureHpa;   // air pressure in hectopascals
  float temperatureC;  // temperature in degrees Celsius
};

// Wraps the BMP280 at I2C address 0x76 (the Adafruit library defaults to 0x77).
class PressureSensor {
 public:
  // Takes the I2C bus the sensor sits on; Wire.begin() must already have run.
  explicit PressureSensor(TwoWire& bus);

  // Finds the sensor and sets its sampling. Returns false if it does not answer.
  bool begin();

  // Reads pressure and temperature once.
  PressureReading read();

 private:
  static const uint8_t kI2cAddress = 0x76;  // our board's BMP280 address
  Adafruit_BMP280 bmp_;
};

#endif
