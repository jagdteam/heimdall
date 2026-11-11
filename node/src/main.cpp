// heimdall node, order of work step 2: read the BMP280 and MPU-6050, print the readings
// over serial every 5 s, show them on the OLED after a boot splash, and arm or disarm
// tamper detection with the button.
#include <Arduino.h>
#include <Wire.h>
#include <button_tracker.h>
#include <tilt_math.h>

#include "arm_state.h"
#include "oled_display.h"
#include "pins.h"
#include "pressure_sensor.h"
#include "reading_range.h"
#include "serial_banner.h"
#include "tilt_sensor.h"

static const uint32_t kSerialBaud = 115200;
static const uint32_t kReadingIntervalMs = 5000;  // one reading every 5 s
static const uint32_t kSampleIntervalMs = 20;     // tamper check while armed

static PressureSensor pressureSensor(Wire);
static TiltSensor tiltSensor(Wire);
static OledDisplay oled;
static bool oledReady = false;  // true once the OLED buffer is allocated; an unplugged screen stays blank
static ArmState armState;
static ButtonTracker button;
static uint32_t lastReadingMs = 0;
static uint32_t lastSampleMs = 0;

// Stops the node for good, repeating the error every 5 s so a late serial monitor still sees it.
static void haltWithError(const char* message) {
  while (true) {
    Serial.printf("ERROR: %s\n", message);
    delay(kReadingIntervalMs);
  }
}

// Returns the angle in degrees between this reading and the reference saved at arming.
static float angleFromReference(float x, float y, float z) {
  return angleBetweenDegrees(x, y, z, armState.refX(), armState.refY(), armState.refZ());
}

// Prints one line with every reading, in a key=value form that is easy to read and to parse.
// tiltDegrees is NAN while not armed, which prints as null.
static void printReading(const PressureReading& pressure, float tiltDegrees) {
  char tilt[16] = "null";
  if (!isnan(tiltDegrees)) {
    snprintf(tilt, sizeof(tilt), "%.1f", tiltDegrees);
  }
  Serial.printf("p_hpa=%.3f temp_c=%.2f tilt_deg=%s armed=%s tamper=%s\n",
                pressure.pressureHpa, pressure.temperatureC, tilt,
                armState.armed() ? "true" : "false", armState.tamper() ? "true" : "false");
}

// Saves and announces tamper, once, the first time it turns true.
static void raiseTamper(const char* why) {
  armState.markTamper();
  Serial.printf("TAMPER: %s\n", why);
}

// At boot, an armed node checks whether it was moved while it was off.
static void checkTamperAtBoot() {
  float x, y, z;
  if (!armState.armed() || armState.tamper() || !tiltSensor.readAcceleration(x, y, z)) {
    return;
  }
  // Only the angle is checked at boot; one reading has no jolt to measure (NAN is ignored).
  if (isTampered(angleFromReference(x, y, z), NAN)) {
    raiseTamper("moved while the node was off");
  }
}

// Takes a fresh gravity reference and arms (or re-arms); does nothing if the sensor gives no reading.
static void armNow() {
  float x, y, z;
  if (!tiltSensor.readAcceleration(x, y, z)) {
    Serial.println("WARNING: MPU-6050 gave an all-zero reading; cannot arm");
    return;
  }
  bool wasArmed = armState.armed();
  armState.arm(x, y, z);
  Serial.println(wasArmed ? "REARMED" : "ARMED");
}

// Polls the button and acts on a short press (arm or re-arm) or a 3 s hold (disarm).
static void handleButton(uint32_t now) {
  bool pressed = digitalRead(PIN_ARM_BUTTON) == LOW;  // pull-up: LOW means pressed
  ButtonEvent event = button.update(pressed, now);
  if (event == ButtonEvent::ShortPress) {
    armNow();
  } else if (event == ButtonEvent::LongHold) {
    armState.disarm();
    Serial.println("DISARMED");
  }
}

// While armed and not yet tampered, checks the tilt and the jolt about every 20 ms.
static void sampleTamper(uint32_t now) {
  if (!armState.armed() || armState.tamper() || now - lastSampleMs < kSampleIntervalMs) {
    return;
  }
  lastSampleMs = now;
  float x, y, z;
  if (!tiltSensor.readAcceleration(x, y, z)) {
    return;
  }
  float rx = armState.refX();
  float ry = armState.refY();
  float rz = armState.refZ();
  float refMagnitude = sqrtf(rx * rx + ry * ry + rz * rz);
  if (isTampered(angleFromReference(x, y, z), joltG(x, y, z, refMagnitude))) {
    raiseTamper("tilt or jolt over the limit");
  }
}

// Reads the BMP280 and marks a value outside its measuring range as unknown (NAN).
static PressureReading readPressureChecked() {
  PressureReading pressure = pressureSensor.read();
  pressure.pressureHpa = rangeCheckedValue(pressure.pressureHpa, kBmp280MinHpa, kBmp280MaxHpa);
  pressure.temperatureC = rangeCheckedValue(pressure.temperatureC, kBmp280MinC, kBmp280MaxC);
  if (isnan(pressure.pressureHpa) || isnan(pressure.temperatureC)) {
    Serial.println("WARNING: BMP280 reading out of range; pressure or temperature unknown");
  }
  return pressure;
}

// Takes a reading every 5 s, prints it and shows it on the OLED.
static void showReadingIfDue(uint32_t now) {
  if (lastReadingMs != 0 && now - lastReadingMs < kReadingIntervalMs) {
    return;
  }
  lastReadingMs = now;

  PressureReading pressure = readPressureChecked();
  float x, y, z;
  float tiltDegrees = NAN;  // stays NAN (null) while not armed
  if (!tiltSensor.readAcceleration(x, y, z)) {
    Serial.println("WARNING: MPU-6050 gave an all-zero reading; tilt unknown");
  } else if (armState.armed()) {
    tiltDegrees = angleFromReference(x, y, z);
  }
  printReading(pressure, tiltDegrees);
  if (oledReady) {
    oled.showReading(pressure.pressureHpa, pressure.temperatureC, tiltDegrees);
  }
}

// Starts serial, the banner and OLED splash, the I2C bus, the button and both sensors; halts
// with a reason if a sensor is missing.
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

  pinMode(PIN_ARM_BUTTON, INPUT_PULLUP);
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);

  if (!pressureSensor.begin()) {
    haltWithError("BMP280 not found at 0x76; check wiring on D21/D22");
  }
  if (!tiltSensor.begin()) {
    haltWithError("MPU-6050 not found at 0x68; check wiring on D21/D22");
  }
  armState.begin();
  checkTamperAtBoot();
  Serial.println("heimdall node: sensors ready");
}

// Polls the button, checks for tamper, and shows a reading when due, all without blocking.
void loop() {
  uint32_t now = millis();
  handleButton(now);
  sampleTamper(now);
  showReadingIfDue(now);
}
