// heimdall node, order of work step 2: read the BMP280 and MPU-6050, print the readings
// over serial every 5 s, show them and the arm status on the OLED after a boot splash, and arm
// or disarm tamper detection with the button.
#include <Arduino.h>
#include <Wire.h>
#include <button_tracker.h>
#include <reference_averager.h>
#include <tamper_detector.h>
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
static const uint32_t kArmSettleMs = 1000;        // after a press, wait for the shaken board to settle
static const int kArmAverageSamples = 25;         // samples averaged into the reference (0.5 s)

// Where the arming sequence is: not running, waiting for the board to settle, or averaging.
enum class ArmPhase { Idle, Settling, Averaging };

static PressureSensor pressureSensor(Wire);
static TiltSensor tiltSensor(Wire);
static OledDisplay oled;
static bool oledReady = false;  // true once the OLED buffer is allocated; an unplugged screen stays blank
static ArmState armState;
static ButtonTracker button;
static ReferenceAverager averager;
static TamperDetector tamperDetector;
static ArmPhase armPhase = ArmPhase::Idle;
static uint32_t armPhaseStartMs = 0;  // when the phase began (Averaging: when the last sample was taken)
static uint32_t lastReadingMs = 0;
static bool readingDue = true;  // set to show a reading at once, such as after an arm or a tamper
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

// Returns the jolt of this reading against the size of the reference saved at arming.
static float joltFromReference(float x, float y, float z) {
  float rx = armState.refX();
  float ry = armState.refY();
  float rz = armState.refZ();
  return joltG(x, y, z, sqrtf(rx * rx + ry * ry + rz * rz));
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

// Returns the status word for the OLED: ARMING, TAMPER, ARMED or UNARMED.
static const char* statusText() {
  if (armPhase != ArmPhase::Idle) {
    return "ARMING";
  }
  if (!armState.armed()) {
    return "UNARMED";
  }
  return armState.tamper() ? "TAMPER" : "ARMED";
}

// Saves and announces tamper, once, the first time it turns true, with the angle and jolt that
// tripped it, then shows a reading at once so the serial line and the OLED say TAMPER.
static void raiseTamper(const char* why, float angleDeg, float jolt) {
  armState.markTamper();
  Serial.printf("TAMPER: %s (angle %.1f deg, jolt %.2f g)\n", why, angleDeg, jolt);
  readingDue = true;
}

// At boot, an armed node checks whether it was moved while it was off. It compares the mean of
// 25 samples (20 ms apart, so one noisy sample cannot trip it) with the saved reference.
static void checkTamperAtBoot() {
  if (!armState.armed() || armState.tamper()) {
    return;
  }
  averager.reset();
  for (int i = 0; i < kArmAverageSamples; ++i) {
    float x, y, z;
    if (tiltSensor.readAcceleration(x, y, z)) {  // a failed read is skipped
      averager.add(x, y, z);
    }
    delay(kSampleIntervalMs);
  }
  float x, y, z;
  if (!averager.mean(x, y, z)) {
    return;
  }
  // Only the angle is checked at boot; a mean has no jolt to measure (NAN is ignored).
  float angle = angleFromReference(x, y, z);
  if (isTampered(angle, NAN)) {
    raiseTamper("moved while the node was off", angle, NAN);
  }
}

// Starts the arming sequence: tamper checks stop until the new reference is taken.
static void startArming(uint32_t now) {
  Serial.println("ARMING");
  armPhase = ArmPhase::Settling;
  armPhaseStartMs = now;
  averager.reset();
  readingDue = true;
}

// Ends the arming sequence: the mean of the samples becomes the reference. With no usable
// sample the node keeps its old state.
static void finishArming() {
  float x, y, z;
  armPhase = ArmPhase::Idle;
  if (!averager.mean(x, y, z)) {
    Serial.println("WARNING: MPU-6050 gave no reading; cannot arm");
  } else {
    bool wasArmed = armState.armed();
    armState.arm(x, y, z);
    tamperDetector.reset();
    Serial.println(wasArmed ? "REARMED" : "ARMED");
  }
  readingDue = true;
}

// Moves the arming sequence on: wait kArmSettleMs for the board to settle, then add one sample
// every 20 ms until kArmAverageSamples are in. A failed read is skipped.
static void stepArming(uint32_t now) {
  if (armPhase == ArmPhase::Settling) {
    if (now - armPhaseStartMs >= kArmSettleMs) {
      armPhase = ArmPhase::Averaging;
      armPhaseStartMs = now;
    }
  } else if (armPhase == ArmPhase::Averaging && now - armPhaseStartMs >= kSampleIntervalMs) {
    armPhaseStartMs = now;
    float x, y, z;
    if (tiltSensor.readAcceleration(x, y, z)) {
      averager.add(x, y, z);
    }
    if (averager.count() >= kArmAverageSamples) {
      finishArming();
    }
  }
}

// Polls the button and acts on a short press (arm or re-arm) or a 3 s hold (disarm, which also
// cancels an arming in progress). A short press during arming is ignored.
static void handleButton(uint32_t now) {
  bool pressed = digitalRead(PIN_ARM_BUTTON) == LOW;  // pull-up: LOW means pressed
  ButtonEvent event = button.update(pressed, now);
  if (event == ButtonEvent::ShortPress && armPhase == ArmPhase::Idle) {
    startArming(now);
  } else if (event == ButtonEvent::LongHold) {
    armPhase = ArmPhase::Idle;
    armState.disarm();
    Serial.println("DISARMED");
    readingDue = true;
  }
}

// While armed and not yet tampered, checks the tilt and the jolt about every 20 ms. A jolt trips
// at once; a tilt must last (see TamperDetector). Paused while arming.
static void sampleTamper(uint32_t now) {
  if (armPhase != ArmPhase::Idle || !armState.armed() || armState.tamper() ||
      now - lastSampleMs < kSampleIntervalMs) {
    return;
  }
  lastSampleMs = now;
  float x, y, z;
  if (!tiltSensor.readAcceleration(x, y, z)) {
    return;
  }
  float angle = angleFromReference(x, y, z);
  float jolt = joltFromReference(x, y, z);
  if (tamperDetector.update(angle, jolt)) {
    raiseTamper("tilt or jolt over the limit", angle, jolt);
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

// Takes a reading every 5 s, or at once when one is due, prints it and shows it on the OLED.
static void showReadingIfDue(uint32_t now) {
  if (!readingDue && lastReadingMs != 0 && now - lastReadingMs < kReadingIntervalMs) {
    return;
  }
  readingDue = false;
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
    oled.showReading(pressure.pressureHpa, pressure.temperatureC, tiltDegrees, statusText());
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

// Polls the button, steps the arming, checks for tamper, and shows a reading when due, all
// without blocking.
void loop() {
  uint32_t now = millis();
  handleButton(now);
  stepArming(now);
  sampleTamper(now);
  showReadingIfDue(now);
  delay(5);  // lets the CPU idle between polls, lowering the ESP32's current draw for the battery budget
}
