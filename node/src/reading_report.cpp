// Builds and prints the reading body, or the reason a reading was skipped.
#include "reading_report.h"

#include <Arduino.h>
#include <esp_timer.h>

void ReadingReport::setBoot(uint32_t boot) { boot_ = boot; }

const char* ReadingReport::report(uint64_t tsMs, float rawHpa, float rawC, double tiltDeg,
                                  bool armed, bool tamper) {
  uint32_t seq = seq_.take();
  skipped_ = true;
  if (fieldFault(rawHpa, kBmp280MinHpa, kBmp280MaxHpa) != FieldFault::None ||
      fieldFault(rawC, kBmp280MinC, kBmp280MaxC) != FieldFault::None) {
    seq_.markSkipped();
    if (formatSkipLine(seq, rawHpa, rawC, seq_.skippedThisBoot(), line_, sizeof(line_)) > 0) {
      Serial.println(line_);
    }
    return nullptr;
  }
  ReadingFields f;
  f.node = "node-01";
  f.boot = boot_;
  f.seq = seq;
  f.tsMs = tsMs;
  f.upMs = (uint64_t)(esp_timer_get_time() / 1000);
  f.pHpa = rawHpa;
  f.tempC = rawC;
  f.tiltDeg = tiltDeg;
  f.armed = armed;
  f.tamper = tamper;
  if (packReadingBody(f, body_, sizeof(body_)) == 0) {
    // Not expected once both values passed the range check; say so rather than stay silent.
    seq_.markSkipped();
    Serial.printf("ERROR: reading seq=%lu skipped: the body did not pack; %lu skipped this boot\n",
                  (unsigned long)seq, (unsigned long)seq_.skippedThisBoot());
    return nullptr;
  }
  Serial.printf("BODY: %s\n", body_);
  skipped_ = false;
  return body_;
}

uint32_t ReadingReport::lastSeq() const { return seq_.last(); }

bool ReadingReport::skipped() const { return skipped_; }
