#include "reading_format.h"

#include <math.h>
#include <stdio.h>

// Formats one value for the screen; NAN becomes "--" so a missing reading never shows as a number.
// snprintf cuts the text to fit and always writes the NUL, so a small buffer cannot overflow.
void formatReadingValue(float value, int decimals, char* out, size_t outSize) {
  if (outSize == 0) {
    return;  // no room even for the NUL
  }
  if (isnan(value)) {
    snprintf(out, outSize, "--");
    return;
  }
  snprintf(out, outSize, "%.*f", decimals, static_cast<double>(value));
}
