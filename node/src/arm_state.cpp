// The node arm and tamper state in flash.
#include "arm_state.h"

static const char* kNamespace = "heimdall";

void ArmState::begin() {
  prefs_.begin(kNamespace, false);  // false = read and write
  armed_ = prefs_.getBool("armed", false);
  tamper_ = prefs_.getBool("tamper", false);
  refX_ = prefs_.getFloat("refx", 0.0f);
  refY_ = prefs_.getFloat("refy", 0.0f);
  refZ_ = prefs_.getFloat("refz", 0.0f);
}

void ArmState::saveFlags() {
  if (prefs_.getBool("armed", false) != armed_) {
    prefs_.putBool("armed", armed_);
  }
  if (prefs_.getBool("tamper", false) != tamper_) {
    prefs_.putBool("tamper", tamper_);
  }
}

void ArmState::arm(float refX, float refY, float refZ) {
  // Save the reference first, so a power cut never leaves "armed" with an old reference.
  if (prefs_.getFloat("refx", 0.0f) != refX) {
    prefs_.putFloat("refx", refX);
  }
  if (prefs_.getFloat("refy", 0.0f) != refY) {
    prefs_.putFloat("refy", refY);
  }
  if (prefs_.getFloat("refz", 0.0f) != refZ) {
    prefs_.putFloat("refz", refZ);
  }
  refX_ = refX;
  refY_ = refY;
  refZ_ = refZ;
  armed_ = true;
  tamper_ = false;
  saveFlags();
}

void ArmState::disarm() {
  armed_ = false;
  tamper_ = false;
  saveFlags();
}

void ArmState::markTamper() {
  tamper_ = true;
  saveFlags();
}
