// heimdall node, order of work step 5: read the BMP280 and MPU-6050 every 5 s, print and show
// the readings and the arm status, arm or disarm tamper detection with the button, publish each
// reading, signed by the ATECC608A, over MQTT with TLS once Wi-Fi is up and the clock is set,
// show REF OK while the server's signed acks say ok, and sound the tamper alarm.
#include <Arduino.h>
#include <Wire.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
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
#include "reading_sender.h"
#include "reading_signer.h"
#include "ref_status.h"
#include "serial_banner.h"
#include "tamper_alarm.h"
#include "tilt_sensor.h"

static const uint32_t kSerialBaud = 115200;
static const uint32_t kReadingIntervalMs = 5000;  // one reading every 5 s
static const uint32_t kWatchdogS = 15;  // a loop pass that takes longer than this reboots the board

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
static ReadingSender readingSender;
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
// The halt keeps feeding the watchdog, so a halted node stays halted and does not reboot every
// 15 s. Today it is only reached from setup(), before the loop task joins the watchdog, so the
// feed is then a harmless no-op; it makes sure a halt added later cannot boot-loop.
static void haltWithError(const char* message) {
  while (true) {
    esp_task_wdt_reset();
    Serial.printf("ERROR: %s\n", message);
    delay(kReadingIntervalMs);
  }
}

// Returns the name of why the chip last reset, such as "power_on" or "task_wdt".
static const char* resetReasonName() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "power_on";
    case ESP_RST_EXT: return "external";
    case ESP_RST_SW: return "software";
    case ESP_RST_PANIC: return "panic";
    case ESP_RST_INT_WDT: return "int_wdt";
    case ESP_RST_TASK_WDT: return "task_wdt";
    case ESP_RST_WDT: return "other_wdt";
    case ESP_RST_DEEPSLEEP: return "deep_sleep";
    case ESP_RST_BROWNOUT: return "brownout";
    case ESP_RST_SDIO: return "sdio";
    default: return "unknown";
  }
}

// Puts the Arduino loop task under the task watchdog. The core already starts the watchdog (5 s,
// reboot on a miss) for the idle task; this sets the timeout to kWatchdogS and adds the loop task
// through the core's own enableLoopWDT(), which is off by default, so the task is added once.
// The core's loop wrapper and loop() each reset the watchdog once per pass.
static void startWatchdog() {
  if (esp_task_wdt_init(kWatchdogS, true) != ESP_OK) {  // true: reboot when it is not fed in time
    Serial.println("WARNING: could not set the task watchdog timeout");
  }
  enableLoopWDT();
}

#ifdef HEIMDALL_HANG_TEST
// Test builds only: typing HANG and Enter makes the loop spin forever without feeding the
// watchdog, so the bench can see the board reboot after kWatchdogS.
static void checkHangCommand() {
  static char line[8];
  static uint8_t length = 0;
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      line[length < sizeof(line) ? length : 0] = '\0';
      if (strcmp(line, "HANG") == 0) {
        Serial.println("HANG: spinning, the watchdog should reboot the board");
        while (true) {
          delay(100);  // never feeds the watchdog
        }
      }
      length = 0;
    } else if (length < sizeof(line) - 1) {
      line[length++] = c;
    } else {
      length = sizeof(line);  // too long to be HANG; wait for the end of the line
    }
  }
}
#endif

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

// Signs one body that ReadingReport packed and puts it in the flash queue; the sender publishes it
// from there, oldest first (loop() calls readingSender.update). When it cannot be queued (boot
// counter failed, chip did not sign), prints why: its seq stays used, so the server sees a gap
// (docs/data-schema.md). Sensor skips are printed by ReadingReport as ERROR lines (decision 0017).
static void sendReading(const char* body) {
  uint32_t seq = readingReport.lastSeq();
  if (bootCounterFailed) {
    // Every reading would carry boot 0, which the server drops as a replay, so a flash fault
    // would look like an attack. Say what it is instead.
    Serial.printf("ERROR: reading seq=%lu not queued: the boot counter in flash failed\n",
                  (unsigned long)seq);
    return;
  }
  uint8_t signature[64];
  bool signed_ = readingSigner.sign(body, seq, signature);  // never queued unsigned
  tiltSensor.discardSample();  // the first MPU-6050 read after a chip command is wrong (tilt_sensor.h)
  if (!signed_) return;  // the signer printed why
  readingSender.queue(body, bootCount, seq, signature);
}

// Takes a reading every 5 s, or at once when one is due, prints it and shows it on the OLED.
// Once the clock is set, numbers it, packs it, signs it and queues it.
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
      sendReading(body);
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
  Serial.printf("BOOT: reset reason %s\n", resetReasonName());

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
  readingSender.begin();
  readingSigner.begin();  // shares the I2C bus with the sensors, so after Wire.begin
  tiltSensor.discardSample();  // the first MPU-6050 read after a chip command is wrong (tilt_sensor.h)
  Serial.println("heimdall node: sensors ready");
  startWatchdog();  // last, so the slow one-time steps above are not timed
}

// Polls the button, feeds the arming sequence one accelerometer sample every 20 ms, follows the
// server's acks and the tamper alarm, and shows a reading when due, all without blocking.
void loop() {
  esp_task_wdt_reset();  // the loop is alive; 15 s without this reboots the board
#ifdef HEIMDALL_HANG_TEST
  checkHangCommand();
#endif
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
  readingSender.update(mqttLink, now);
  delay(5);  // lets the CPU idle between polls, lowering the ESP32's current draw for the battery budget
}
