// The node arm and tamper state in the ESP32 flash (NVS), so it survives a reboot.
#ifndef ARM_STATE_H
#define ARM_STATE_H

#include <Preferences.h>
#include <arm_record.h>

// Thin flash storage for one ArmRecord, kept as a single block under one key so a power cut
// can never leave armed, tamper and the reference out of step. The logic lives in ArmSequence.
class ArmState {
 public:
  // Opens the flash namespace "heimdall". Returns false when it cannot be opened.
  bool begin();

  // Reads the saved record into out. A board with nothing saved gets the default record
  // (disarmed) and true. Returns false when the namespace is not open or the saved block is
  // the wrong size or does not decode.
  bool load(ArmRecord& out);

  // Saves the record as one block, writing only when it differs from what is stored, to
  // spare the flash. Returns false when the namespace is not open or the write came up short.
  bool save(const ArmRecord& record);

 private:
  Preferences prefs_;
  bool open_ = false;  // true once begin() has opened the namespace
};

#endif
