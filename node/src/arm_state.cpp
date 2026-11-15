// The node arm and tamper state in flash.
#include "arm_state.h"

#include <string.h>

static const char* kNamespace = "heimdall";
static const char* kKey = "state";

bool ArmState::begin() {
  open_ = prefs_.begin(kNamespace, false);  // false = read and write
  return open_;
}

bool ArmState::load(ArmRecord& out) {
  if (!open_) {
    return false;
  }
  if (!prefs_.isKey(kKey)) {
    out = ArmRecord();  // a new board: disarmed
    return true;
  }
  if (prefs_.getBytesLength(kKey) != kArmRecordBytes) {
    return false;
  }
  uint8_t bytes[kArmRecordBytes];
  if (prefs_.getBytes(kKey, bytes, sizeof(bytes)) != kArmRecordBytes) {
    return false;
  }
  return decodeArmRecord(bytes, sizeof(bytes), out);
}

bool ArmState::save(const ArmRecord& record) {
  if (!open_) {
    return false;
  }
  uint8_t next[kArmRecordBytes];
  uint8_t stored[kArmRecordBytes];
  encodeArmRecord(record, next);
  if (prefs_.getBytes(kKey, stored, sizeof(stored)) == kArmRecordBytes &&
      memcmp(next, stored, sizeof(next)) == 0) {
    return true;  // already saved
  }
  return prefs_.putBytes(kKey, next, sizeof(next)) == kArmRecordBytes;
}
