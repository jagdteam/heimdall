// Builds the schema reading body for each 5 s reading and prints it on serial.
#ifndef READING_REPORT_H
#define READING_REPORT_H

#include <reading_body.h>
#include <stdint.h>

// Numbers every reading taken after the clock is set and prints its body.
class ReadingReport {
 public:
  // Sets the boot count that goes in every body.
  void setBoot(uint32_t boot);

  // Packs one reading with the next seq and timestamp tsMs, prints "BODY: <body>" and returns
  // the body (valid until the next call), or prints "ERROR: reading skipped: pressure or
  // temperature unknown" and returns nullptr when the body cannot be packed. seq goes up by 1
  // either way. tiltDeg is NAN when not armed.
  const char* report(uint64_t tsMs, double pHpa, double tempC, double tiltDeg, bool armed,
                     bool tamper);

  // The seq of the last reading taken.
  uint32_t lastSeq() const;

  // True when the last reading was skipped, so no reference pressure went out.
  bool skipped() const;

 private:
  uint32_t boot_ = 0;
  uint32_t seq_ = 0;
  bool skipped_ = false;
  char body_[kReadingBodyMax] = {};
};

#endif
