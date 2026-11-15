// Button debounce and short-press / long-hold detection.
#include "button_tracker.h"

ButtonEvent ButtonTracker::update(bool pressed, uint32_t nowMs) {
  // Restart the debounce clock whenever the level changes.
  if (pressed != raw_) {
    raw_ = pressed;
    rawSinceMs_ = nowMs;
  }

  // The level counts once it has held still for the debounce time.
  // Unsigned subtraction stays correct when millis() wraps around.
  if (raw_ != stable_ && nowMs - rawSinceMs_ >= kDebounceMs) {
    stable_ = raw_;
    if (stable_) {
      pressedAtMs_ = nowMs;
      holdReported_ = false;
      return ButtonEvent::None;
    }
    return holdReported_ ? ButtonEvent::None : ButtonEvent::ShortPress;
  }

  if (stable_ && !holdReported_ && nowMs - pressedAtMs_ >= kHoldMs) {
    holdReported_ = true;
    return ButtonEvent::LongHold;
  }
  return ButtonEvent::None;
}
