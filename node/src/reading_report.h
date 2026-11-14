// Builds the schema reading body for each 5 s reading and prints it on serial.
#ifndef READING_REPORT_H
#define READING_REPORT_H

#include <reading_body.h>
#include <reading_skip.h>
#include <stdint.h>

// Numbers every reading taken after the clock is set and prints its body, or says why it was
// skipped (decision 0017 in the team brain).
class ReadingReport {
 public:
  // Sets the boot count that goes in every body.
  void setBoot(uint32_t boot);

  // Takes the next seq and packs one reading with timestamp tsMs. rawHpa and rawC are the
  // BMP280's values as read, before any range check. Prints "BODY: <body>" and returns the body
  // (valid until the next call). When pressure or temperature is unusable, the reading is
  // skipped: prints one ERROR line naming the field, why, the raw value, and the skips this
  // boot, and returns nullptr. The seq is used up either way. tiltDeg is NAN when not armed.
  const char* report(uint64_t tsMs, float rawHpa, float rawC, double tiltDeg, bool armed,
                     bool tamper);

  // The seq of the last reading taken.
  uint32_t lastSeq() const;

  // True when the last reading was skipped, so no reference pressure went out.
  bool skipped() const;

 private:
  uint32_t boot_ = 0;
  ReadingSeq seq_;
  bool skipped_ = false;
  char body_[kReadingBodyMax] = {};
  char line_[kSkipLineMax] = {};
};

#endif
