// The BMP280 on the node: air pressure and temperature.
#include "pressure_sensor.h"

PressureSensor::PressureSensor(TwoWire& bus) : bmp_(&bus) {}

bool PressureSensor::begin() {
  if (!bmp_.begin(kI2cAddress)) {
    return false;
  }
  // Continuous measuring with high pressure oversampling and the IIR filter,
  // the Bosch datasheet's indoor setting: steady readings, small noise.
  bmp_.setSampling(Adafruit_BMP280::MODE_NORMAL,
                   Adafruit_BMP280::SAMPLING_X2,    // temperature oversampling
                   Adafruit_BMP280::SAMPLING_X16,   // pressure oversampling
                   Adafruit_BMP280::FILTER_X16,     // smooths quick air bumps
                   Adafruit_BMP280::STANDBY_MS_500);
  return true;
}

PressureReading PressureSensor::read() {
  PressureReading reading;
  reading.pressureHpa = bmp_.readPressure() / 100.0f;  // the library returns pascals
  reading.temperatureC = bmp_.readTemperature();
  return reading;
}
