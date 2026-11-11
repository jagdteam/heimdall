// heimdall node, order of work step 2: read the BMP280 and MPU-6050 and print
// pressure, temperature and tilt over serial every 5 s. The OLED shows a splash at
// boot, then the same three readings, refreshed with each one.
#include <Arduino.h>
#include <Wire.h>

#include "oled_display.h"
#include "pins.h"
#include "pressure_sensor.h"
#include "reading_range.h"
#include "serial_banner.h"
#include "tilt_sensor.h"

static const uint32_t kSerialBaud = 115200;
static const uint32_t kReadingIntervalMs = 5000;  // one reading every 5 s

static PressureSensor pressureSensor(Wire);
static TiltSensor tiltSensor(Wire);
static OledDisplay oled;
static bool oledReady = false;  // true once the OLED buffer is allocated; an unplugged screen stays blank
static uint32_t lastReadingMs = 0;

// Stops the node for good, repeating the error every 5 s so a late serial monitor still sees it.
static void haltWithError(const char* message) {
  while (true) {
    Serial.printf("ERROR: %s\n", message);
    delay(kReadingIntervalMs);
  }
}

// Prints one line with every reading, in a key=value form that is easy to read and to parse.
static void printReading(const PressureReading& pressure, float tiltDegrees) {
  Serial.printf("p_hpa=%.3f temp_c=%.2f tilt_deg=%.1f\n",
                pressure.pressureHpa, pressure.temperatureC, tiltDegrees);
}

// Starts serial and the I2C bus, then both sensors; halts with a reason if one is missing.
void setup() {
  Serial.begin(kSerialBaud);
  delay(300);  // let the serial monitor attach so the banner is not cut off
  SerialBanner(Serial).play();

  oledReady = oled.begin();
  if (!oledReady) {
    Serial.println("WARNING: no memory for the OLED buffer; skipping the screen");
  } else {
    oled.playSplash();
  }

  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);

  if (!pressureSensor.begin()) {
    haltWithError("BMP280 not found at 0x76; check wiring on D21/D22");
  }
  if (!tiltSensor.begin()) {
    haltWithError("MPU-6050 not found at 0x68; check wiring on D21/D22");
  }
  Serial.println("heimdall node: sensors ready");
}

// Takes a reading every 5 s, prints it and shows it on the OLED, without blocking, so later steps can add work here.
void loop() {
  uint32_t now = millis();
  if (lastReadingMs != 0 && now - lastReadingMs < kReadingIntervalMs) {
    return;
  }
  lastReadingMs = now;

  PressureReading pressure = pressureSensor.read();
  pressure.pressureHpa = rangeCheckedValue(pressure.pressureHpa, kBmp280MinHpa, kBmp280MaxHpa);
  pressure.temperatureC = rangeCheckedValue(pressure.temperatureC, kBmp280MinC, kBmp280MaxC);
  if (isnan(pressure.pressureHpa) || isnan(pressure.temperatureC)) {
    Serial.println("WARNING: BMP280 reading out of range; pressure or temperature unknown");
  }
  float tiltDegrees = tiltSensor.readTiltDegrees();
  if (isnan(tiltDegrees)) {
    Serial.println("WARNING: MPU-6050 gave an all-zero reading; tilt unknown");
  }
  printReading(pressure, tiltDegrees);
  if (oledReady) {
    oled.showReading(pressure.pressureHpa, pressure.temperatureC, tiltDegrees);
  }
}
