// The boot counter in the ESP32 flash (NVS): how many times this node has started.
#ifndef BOOT_COUNTER_H
#define BOOT_COUNTER_H

#include <Preferences.h>
#include <stdint.h>

// Counts boots under the key "boot" in the flash namespace "heimdall".
class BootCounter {
 public:
  // Opens the namespace, reads the count (a missing key counts as 0), adds 1 and saves it.
  // On success sets boot to the new count and returns true. Returns false on any failure
  // (cannot open, or the write came up short) and sets boot to 0.
  bool begin(uint32_t& boot);

 private:
  Preferences prefs_;
};

#endif
