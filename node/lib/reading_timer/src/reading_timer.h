// The 5 s reading schedule, free of Arduino code so it is tested on the host.
#ifndef READING_TIMER_H
#define READING_TIMER_H

#include <stdint.h>

// Decides whether a reading is taken now and moves lastMs, the time the current slot began
// (0 before the first reading). Returns true when `due` is set or lastMs is 0 (lastMs = now);
// false while now - lastMs < intervalMs (lastMs unchanged, unsigned so millis() wraparound
// works); otherwise true with lastMs += intervalMs, so the schedule keeps its phase instead of
// slipping by the loop's lateness. If the loop fell a whole interval or more behind, lastMs =
// now instead, so no burst of catch-up readings follows.
bool takeReadingSlot(uint32_t now, uint32_t intervalMs, bool due, uint32_t& lastMs);

#endif
