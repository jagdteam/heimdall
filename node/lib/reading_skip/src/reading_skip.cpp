#include "reading_skip.h"

#include <math.h>
#include <stdio.h>

FieldFault fieldFault(float raw, float minValue, float maxValue) {
  if (isnan(raw) || isinf(raw)) {
    return FieldFault::NoValue;
  }
  if (raw < minValue || raw > maxValue) {
    return FieldFault::OutOfRange;
  }
  return FieldFault::None;
}

uint32_t ReadingSeq::take() { return next_++; }

uint32_t ReadingSeq::last() const { return next_ - 1; }

void ReadingSeq::markSkipped() { skipped_++; }

uint32_t ReadingSeq::skippedThisBoot() const { return skipped_; }

// Appends ", " (after the first field) and one field's fault to out at *len. Returns false
// when it does not fit.
static bool appendFault(const char* name, float raw, float minValue, float maxValue, bool first,
                        char* out, size_t outSize, size_t* len) {
  FieldFault fault = fieldFault(raw, minValue, maxValue);
  if (fault == FieldFault::None) {
    return true;
  }
  const char* sep = first ? "" : ", ";
  int n;
  if (fault == FieldFault::NoValue) {
    n = snprintf(out + *len, outSize - *len, "%s%s no value from the BMP280", sep, name);
  } else {
    n = snprintf(out + *len, outSize - *len, "%s%s out of range (read %.2f, BMP280 range %.0f to %.0f)",
                 sep, name, raw, minValue, maxValue);
  }
  if (n < 0 || (size_t)n >= outSize - *len) {
    return false;
  }
  *len += (size_t)n;
  return true;
}

size_t formatSkipLine(uint32_t seq, float rawHpa, float rawC, uint32_t skippedThisBoot, char* out,
                      size_t outSize) {
  if (outSize == 0) {
    return 0;
  }
  out[0] = '\0';
  bool hpaBad = fieldFault(rawHpa, kBmp280MinHpa, kBmp280MaxHpa) != FieldFault::None;
  bool cBad = fieldFault(rawC, kBmp280MinC, kBmp280MaxC) != FieldFault::None;
  if (!hpaBad && !cBad) {
    return 0;
  }
  int n = snprintf(out, outSize, "ERROR: reading seq=%lu skipped: ", (unsigned long)seq);
  size_t len = n < 0 ? outSize : (size_t)n;
  bool fits = len < outSize &&
              appendFault("p_hpa", rawHpa, kBmp280MinHpa, kBmp280MaxHpa, true, out, outSize, &len) &&
              appendFault("temp_c", rawC, kBmp280MinC, kBmp280MaxC, !hpaBad, out, outSize, &len);
  if (fits) {
    n = snprintf(out + len, outSize - len, "; %lu skipped this boot", (unsigned long)skippedThisBoot);
    fits = n >= 0 && (size_t)n < outSize - len;
    len += fits ? (size_t)n : 0;
  }
  if (!fits) {
    out[0] = '\0';
    return 0;
  }
  return len;
}
