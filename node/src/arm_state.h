// The node arm and tamper state, kept in the ESP32 flash (NVS) so it survives a reboot.
#ifndef ARM_STATE_H
#define ARM_STATE_H

#include <Preferences.h>

// Holds armed, tamper and the gravity reference taken at arming. Every change is
// written to flash at once, and only the values that actually changed are written,
// to spare the flash.
class ArmState {
 public:
  // Opens the flash namespace "heimdall" and loads the saved state (disarmed on a new board).
  void begin();

  // Arms with a fresh gravity reference (x, y, z) and clears tamper. Also used to re-arm.
  void arm(float refX, float refY, float refZ);

  // Disarms and clears tamper.
  void disarm();

  // Sets tamper to true. Only arm() or disarm() clear it again.
  void markTamper();

  bool armed() const { return armed_; }
  bool tamper() const { return tamper_; }
  float refX() const { return refX_; }
  float refY() const { return refY_; }
  float refZ() const { return refZ_; }

 private:
  // Writes armed and tamper to flash if they differ from what is saved.
  void saveFlags();

  Preferences prefs_;
  bool armed_ = false;
  bool tamper_ = false;
  float refX_ = 0.0f;
  float refY_ = 0.0f;
  float refZ_ = 0.0f;
};

#endif
