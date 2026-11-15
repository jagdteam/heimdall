#include "reading_body.h"

#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

namespace {

// True when the node id matches [a-z0-9-]{1,32}.
bool validNodeId(const char* id) {
  if (id == nullptr) {
    return false;
  }
  size_t len = 0;
  for (; id[len] != '\0'; len++) {
    char c = id[len];
    bool ok = (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-';
    if (!ok || len >= 32) {
      return false;
    }
  }
  return len >= 1;
}

// Formats `value` with `decimals` decimals into `buf` and drops the minus sign of a "-0.00" style result.
void formatNumber(double value, int decimals, char* buf, size_t bufSize) {
  snprintf(buf, bufSize, "%.*f", decimals, value);
  if (buf[0] != '-') {
    return;
  }
  for (const char* p = buf + 1; *p != '\0'; p++) {
    if (*p != '0' && *p != '.') {
      return;  // a real negative number keeps its sign
    }
  }
  memmove(buf, buf + 1, strlen(buf));  // moves the NUL too
}

}  // namespace

// Packs one reading as schema v1 JSON; returns the body length, or 0 (with `out` emptied) when it cannot be sent as is.
size_t packReadingBody(const ReadingFields& f, char* out, size_t outSize) {
  if (outSize == 0) {
    return 0;  // no room even for the NUL
  }
  out[0] = '\0';
  if (!validNodeId(f.node) || !isfinite(f.pHpa) || !isfinite(f.tempC) || isinf(f.tiltDeg)) {
    return 0;
  }
  char p[40];
  char t[40];
  char tilt[40];
  formatNumber(f.pHpa, 3, p, sizeof(p));
  formatNumber(f.tempC, 2, t, sizeof(t));
  if (isnan(f.tiltDeg)) {
    snprintf(tilt, sizeof(tilt), "null");
  } else {
    formatNumber(f.tiltDeg, 1, tilt, sizeof(tilt));
  }
  int n = snprintf(out, outSize,
                   "{\"v\":1,\"node\":\"%s\",\"boot\":%" PRIu32 ",\"seq\":%" PRIu32 ",\"ts\":%" PRIu64
                   ",\"up_ms\":%" PRIu64 ",\"p_hpa\":%s,\"temp_c\":%s,\"tilt_deg\":%s,\"armed\":%s,\"tamper\":%s}",
                   f.node, f.boot, f.seq, f.tsMs, f.upMs, p, t, tilt, f.armed ? "true" : "false",
                   f.tamper ? "true" : "false");
  if (n < 0 || static_cast<size_t>(n) >= outSize) {
    out[0] = '\0';  // did not fit: never hand back a cut body
    return 0;
  }
  return static_cast<size_t>(n);
}
