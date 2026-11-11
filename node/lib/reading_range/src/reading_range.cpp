#include "reading_range.h"

#include <math.h>

// The comparison is false for NAN, so a NAN value also falls through to the NAN return.
float rangeCheckedValue(float value, float minValue, float maxValue) {
  if (value >= minValue && value <= maxValue) {
    return value;
  }
  return NAN;
}
