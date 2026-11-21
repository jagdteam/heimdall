#include "tamper_alarm.h"

#include <Arduino.h>
#include <alarm_pattern.h>

#include "pins.h"

// Buzzer pitch in Hz: a typical passive buzzer is loudest near 2700 Hz. Adjust on the board if
// it sounds quiet.
static const uint32_t kAlarmToneHz = 2700;

static AlarmPattern pattern;
static bool seenFirstUpdate = false;  // false until the first update after boot
static bool lastTamper = false;       // tamper as of the previous update
static bool toneSounding = false;     // true while tone() is running

// Sets the LED pin as an output, off.
void TamperAlarm::begin() {
  pinMode(PIN_LED_ORANGE, OUTPUT);
  digitalWrite(PIN_LED_ORANGE, LOW);
}

// Starts or stops the pattern on a change of tamper, then follows the LED and the buzzer.
void TamperAlarm::update(bool tamper, uint32_t nowMs) {
  if (seenFirstUpdate && tamper != lastTamper) {
    if (tamper) {
      pattern.start(nowMs);
    } else {
      pattern.stop();
    }
  }
  seenFirstUpdate = true;
  lastTamper = tamper;
  digitalWrite(PIN_LED_ORANGE, tamper ? HIGH : LOW);

  bool wantTone = pattern.toneOn(nowMs);
  if (wantTone && !toneSounding) {
    tone(PIN_BUZZER, kAlarmToneHz);
  } else if (!wantTone && toneSounding) {
    noTone(PIN_BUZZER);
  }
  toneSounding = wantTone;
}
