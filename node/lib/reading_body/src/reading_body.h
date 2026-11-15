// Packs one reading into the JSON body of docs/data-schema.md (v1), free of Arduino code so it is tested on the host.
#ifndef READING_BODY_H
#define READING_BODY_H

#include <stddef.h>
#include <stdint.h>

// A buffer size that always fits a body: the longest one is under 200 bytes (32 char node id, 64-bit times).
const size_t kReadingBodyMax = 256;

// One reading, with the fields of the schema's "Reading (node to server)" table.
struct ReadingFields {
  const char* node;  // node id, [a-z0-9-]{1,32}
  uint32_t boot;
  uint32_t seq;
  uint64_t tsMs;     // UTC ms since the Unix epoch
  uint64_t upMs;     // ms since this boot
  double pHpa;       // 3 decimals
  double tempC;      // 2 decimals
  double tiltDeg;    // 1 decimal; NAN prints null (not armed)
  bool armed;
  bool tamper;
};

// Writes the body (no spaces, keys in schema order) into `out` and returns its length without the NUL.
// Returns 0 when the node id is not [a-z0-9-]{1,32}, pHpa or tempC is NAN or infinite, tiltDeg is infinite,
// or the body plus NUL does not fit outSize; `out` is then left as an empty string when outSize > 0.
size_t packReadingBody(const ReadingFields& f, char* out, size_t outSize);

#endif
