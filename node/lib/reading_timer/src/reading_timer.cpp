#include "reading_timer.h"

bool takeReadingSlot(uint32_t now, uint32_t intervalMs, bool due, uint32_t& lastMs) {
  if (due || lastMs == 0) {
    lastMs = now;
    return true;
  }
  if (now - lastMs < intervalMs) {
    return false;
  }
  lastMs += intervalMs;
  if (now - lastMs >= intervalMs) {
    lastMs = now;
  }
  return true;
}
