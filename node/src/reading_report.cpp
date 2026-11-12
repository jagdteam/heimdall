// Builds and prints the reading body.
#include "reading_report.h"

#include <Arduino.h>
#include <esp_timer.h>
#include <reading_body.h>

void ReadingReport::setBoot(uint32_t boot) { boot_ = boot; }

void ReadingReport::report(uint64_t tsMs, double pHpa, double tempC, double tiltDeg, bool armed,
                           bool tamper) {
  ReadingFields f;
  f.node = "node-01";
  f.boot = boot_;
  f.seq = seq_++;
  f.tsMs = tsMs;
  f.upMs = (uint64_t)(esp_timer_get_time() / 1000);
  f.pHpa = pHpa;
  f.tempC = tempC;
  f.tiltDeg = tiltDeg;
  f.armed = armed;
  f.tamper = tamper;
  char body[kReadingBodyMax];
  if (packReadingBody(f, body, sizeof(body)) == 0) {
    Serial.println("ERROR: reading skipped: pressure or temperature unknown");
    skipped_ = true;
    return;
  }
  Serial.printf("BODY: %s\n", body);
  skipped_ = false;
}

bool ReadingReport::skipped() const { return skipped_; }
