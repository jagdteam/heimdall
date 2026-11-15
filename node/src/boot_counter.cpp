// The boot counter in flash.
#include "boot_counter.h"

static const char* kNamespace = "heimdall";
static const char* kKey = "boot";

bool BootCounter::begin(uint32_t& boot) {
  boot = 0;
  if (!prefs_.begin(kNamespace, false)) {  // false = read and write
    return false;
  }
  uint32_t next = prefs_.getUInt(kKey, 0) + 1;
  if (prefs_.putUInt(kKey, next) != sizeof(next)) {
    return false;
  }
  boot = next;
  return true;
}
