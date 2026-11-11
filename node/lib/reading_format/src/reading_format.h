// Turns a sensor value into short text for the OLED, free of Arduino code so it is tested on the host.
#ifndef READING_FORMAT_H
#define READING_FORMAT_H

#include <stddef.h>

// Writes `value` with `decimals` decimals into `out` ("1011.31"), or "--" when value is NAN.
// The text is always NUL-terminated and cut short rather than written past outSize.
void formatReadingValue(float value, int decimals, char* out, size_t outSize);

#endif
