// heimdall node, order of work step 5: read the BMP280 and MPU-6050 every 5 s, print and show
// the readings and the arm status, arm or disarm tamper detection with the button, publish each
// reading, signed by the ATECC608A, over MQTT with TLS once Wi-Fi is up and the clock is set,
// show REF OK while the server's signed acks say ok, and sound the tamper alarm.
#include <Arduino.h>
#include <Wire.h>
#include <arm_sequence.h>
#include <button_tracker.h>

#include "arm_events.h"
#include "arm_state.h"
#include "boot_counter.h"
#include "oled_display.h"
#include "pins.h"
#include "mqtt_link.h"
#include "net_link.h"
#include "pressure_sensor.h"
#include "reading_range.h"
#include "reading_report.h"
#include "reading_signer.h"
#include "ref_status.h"
#include "serial_banner.h"
#include "tamper_alarm.h"
#include "tilt_sensor.h"

static const uint32_t kSerialBaud = 115200;
static const uint32_t kReadingIntervalMs = 5000;  // one reading every 5 s

static PressureSensor pressureSensor(Wire);
static TiltSensor tiltSensor(Wire);
static OledDisplay oled;
static bool oledReady = false;  // true once the OLED buffer is allocated; an unplugged screen stays blank
static ArmState armState;
static ArmSequence sequence;
static ButtonTracker button;
static BootCounter bootCounter;
static NetLink netLink;
static MqttLink mqttLink;
static ReadingReport readingReport;
static ReadingSigner readingSigner;
static bool bootCounterFailed = false;  // true when the flash boot counter could not be updated
static TamperAlarm tamperAlarm;
static ArmEvents armEvents(sequence, armState, tiltSensor);
static RefStatus refStatus;
static uint32_t bootCount = 0;  // this boot's number from flash, 0 when the counter failed
static PressureReading shown = {NAN, NAN};  // the values on the OLED, kept for a redraw between readings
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

// Prints one line with every reading, in a key=value form that is easy to read and to parse.
// tiltDegrees is NAN while not armed, which prints as null.
static void printReading(const PressureReading& pressure, float tiltDegrees) {
  char tilt[16] = "null";
  if (!isnan(tiltDegrees)) {
    snprintf(tilt, sizeof(tilt), "%.1f", tiltDegrees);
  }
  const ArmRecord& record = sequence.record();
  Serial.printf("p_hpa=%.3f temp_c=%.2f tilt_deg=%s armed=%s tamper=%s\n",
                pressure.pressureHpa, pressure.temperatureC, tilt,
                record.armed ? "true" : "false", record.tamper ? "true" : "false");
}

// Returns the status word for the OLED: ARMING, TAMPER, FLASH ERR (boot counter failed), NO REF
// (last reading skipped), ARMED or UNARMED, in that order of priority.
static const char* statusText() {
  if (sequence.phase() != ArmPhase::Idle) {
    return "ARMING";
  }
  if (sequence.record().armed && sequence.record().tamper) {
    return "TAMPER";
  }
  if (bootCounterFailed) {
    return "FLASH ERR";
  }
  if (readingReport.skipped()) {
    return "NO REF";
  }
  return sequence.record().armed ? "ARMED" : "UNARMED";
}

// Redraws the OLED: pressure, temperature, the REF line and the status word.
static void drawScreen() {
  if (oledReady) {
    oled.showReading(shown.pressureHpa, shown.temperatureC, refStatus.line(), statusText());
  }
}

// Passes an arm event on, and shows a reading at once when the event asks for it.
static void announce(ArmEvent event) {
  armEvents.announce(event);
  if (armEvents.takeShowNow()) {
    readingDue = true;
  }
}

// Returns the BMP280 reading with each value outside its measuring range marked unknown (NAN),
// for the serial line and the OLED. The raw values go to ReadingReport, which names them when it
// skips a reading.
static PressureReading rangeChecked(const PressureReading& raw) {
  PressureReading pressure = raw;
  pressure.pressureHpa = rangeCheckedValue(raw.pressureHpa, kBmp280MinHpa, kBmp280MaxHpa);
  pressure.temperatureC = rangeCheckedValue(raw.temperatureC, kBmp280MinC, kBmp280MaxC);
  return pressure;
}

// Signs and publishes one body that ReadingReport packed. When it cannot go out (boot counter
// failed, broker down, last one waiting for its PUBACK, chip did not sign), prints why: its seq
// stays used, so the server sees a gap (docs/data-schema.md). Sensor skips are printed by
// ReadingReport as ERROR lines (decision 0017); replaying from flash is step 6.
static void sendReading(const char* body, uint32_t now) {
  uint32_t seq = readingReport.lastSeq();
  if (bootCounterFailed) {
    // Every reading would carry boot 0, which the server drops as a replay, so a flash fault
    // would look like an attack. Say what it is instead.
    Serial.printf("ERROR: reading seq=%lu not sent: the boot counter in flash failed\n",
                  (unsigned long)seq);
    return;
  }
  if (!mqttLink.connected()) {
    Serial.printf("WARNING: reading seq=%lu not sent: broker not connected\n", (unsigned long)seq);
    return;
  }
  if (mqttLink.busy()) {
    Serial.printf("WARNING: reading seq=%lu not sent: previous reading still waits for its PUBACK\n",
                  (unsigned long)seq);
    return;
  }
  const char* message = readingSigner.sign(body, seq);  // never sent unsigned
  tiltSensor.discardSample();  // the first MPU-6050 read after a chip command is wrong (tilt_sensor.h)
  if (message == nullptr) return;  // the signer printed why
  int id = mqttLink.publish(message, now);
  if (id < 0) {
    Serial.printf("WARNING: reading seq=%lu not sent: MQTT client refused it\n", (unsigned long)seq);
    return;
  }
  Serial.printf("SENT: seq=%lu msg=%d sign_ms=%lu\n", (unsigned long)seq, id,
                (unsigned long)readingSigner.lastSignMs());
}

// Takes a reading every 5 s, or at once when one is due, prints it and shows it on the OLED.
// Once the clock is set, numbers it, packs it and publishes it.
static void showReadingIfDue(uint32_t now) {
  if (!readingDue && lastReadingMs != 0 && now - lastReadingMs < kReadingIntervalMs) {
    return;
  }
  readingDue = false;
  lastReadingMs = now;

  PressureReading raw = pressureSensor.read();
  PressureReading pressure = rangeChecked(raw);
  float x, y, z;
  float tiltDegrees = NAN;  // stays NAN (null) while not armed
  if (!tiltSensor.readAcceleration(x, y, z)) {
    Serial.println("WARNING: MPU-6050 gave an all-zero reading; tilt unknown");
  } else if (sequence.record().armed) {
    tiltDegrees = sequence.angleFromReference(x, y, z);
  }
  printReading(pressure, tiltDegrees);
  if (netLink.clockSet()) {
    const char* body = readingReport.report(netLink.nowEpochMs(), raw.pressureHpa,
                                            raw.temperatureC, tiltDegrees,
                                            sequence.record().armed, sequence.record().tamper);
    if (body != nullptr) {
      sendReading(body, now);
    }
  } else if (isnan(pressure.pressureHpa) || isnan(pressure.temperatureC)) {
    Serial.println(
        "WARNING: BMP280 pressure or temperature unusable; readings start once the clock is set");
  }
  shown = pressure;
  drawScreen();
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
  armEvents.load();
  tamperAlarm.begin();
  tamperAlarm.update(sequence.record().tamper, millis());  // a saved tamper stays silent; one found next beeps
  refStatus.begin();
  armEvents.checkAtBoot();
  uint32_t boot = 0;
  if (!bootCounter.begin(boot)) {
    Serial.println("ERROR: could not update the boot counter in flash");
    bootCounterFailed = true;
  }
  readingReport.setBoot(boot);
  bootCount = boot;
  netLink.begin();
  mqttLink.begin();
  readingSigner.begin();  // shares the I2C bus with the sensors, so after Wire.begin
  tiltSensor.discardSample();  // the first MPU-6050 read after a chip command is wrong (tilt_sensor.h)
  Serial.println("heimdall node: sensors ready");
}

// Polls the button, feeds the arming sequence one accelerometer sample every 20 ms, follows the
// server's acks and the tamper alarm, and shows a reading when due, all without blocking.
void loop() {
  uint32_t now = millis();
  bool pressed = digitalRead(PIN_ARM_BUTTON) == LOW;  // pull-up: LOW means pressed
  netLink.poll();
  mqttLink.poll(netLink.wifiUp(), now);
  if (refStatus.update(mqttLink, bootCount, readingReport.lastSeq())) {
    drawScreen();  // the REF line changed between readings
  }
  announce(sequence.onButton(button.update(pressed, now), now));
  if (now - lastSampleMs >= kSampleIntervalMs) {
    lastSampleMs = now;
    float x = 0, y = 0, z = 0;
    bool ok = tiltSensor.readAcceleration(x, y, z);
    announce(sequence.onSample(ok, x, y, z, button.isBusy(now), now));
  }
  tamperAlarm.update(sequence.record().tamper, now);
  showReadingIfDue(now);
  delay(5);  // lets the CPU idle between polls, lowering the ESP32's current draw for the battery budget
}
