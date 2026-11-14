// Skipped readings (decision 0017 in the team brain): why each field failed, the seq a skip uses
// up, and the per-boot count, free of Arduino code so it is tested on the host.
#ifndef READING_SKIP_H
#define READING_SKIP_H

#include <stddef.h>
#include <stdint.h>

#include "reading_range.h"

// A buffer size that always fits a skip line: both fields at +-FLT_MAX (39 digits each) and
// the largest seq and count come to about 260 bytes.
const size_t kSkipLineMax = 320;

// What is wrong with one sensor value.
enum class FieldFault {
  None,        // within the sensor's range
  NoValue,     // NAN or infinite: the sensor gave no number
  OutOfRange,  // a number, but outside what the sensor can measure
};

// Classifies raw against [minValue, maxValue], limits included.
FieldFault fieldFault(float raw, float minValue, float maxValue);

// Hands out seq numbers and counts the readings skipped this boot. A skipped reading still
// takes its seq, so the server sees the gap as a missed reading (docs/data-schema.md).
class ReadingSeq {
 public:
  // Returns the next seq (0 first) and moves on.
  uint32_t take();

  // The seq last returned by take().
  uint32_t last() const;

  // Counts the reading just taken as skipped.
  void markSkipped();

  // How many readings were skipped since boot.
  uint32_t skippedThisBoot() const;

 private:
  uint32_t next_ = 0;
  uint32_t skipped_ = 0;
};

// Writes the one ERROR line (no newline) for reading seq when the BMP280's raw pressure (hPa)
// or temperature (C) is faulty: each bad field by its schema name, why, the raw value when
// there is one, and the skip count. Example:
//   ERROR: reading seq=7 skipped: p_hpa no value from the BMP280; 1 skipped this boot
// Returns the length, or 0 with `out` empty when both values are fine or the line does not fit.
size_t formatSkipLine(uint32_t seq, float rawHpa, float rawC, uint32_t skippedThisBoot, char* out,
                      size_t outSize);

#endif
