// Turns the raw button level into short-press and long-hold events, free of Arduino code.
#ifndef BUTTON_TRACKER_H
#define BUTTON_TRACKER_H

#include <stdint.h>

// What the button just did.
enum class ButtonEvent { None, ShortPress, LongHold };

// Debounces one button (30 ms) and tells a short press from a 3000 ms hold.
// A short press is reported on release; a hold is reported once when it reaches 3000 ms,
// and its release then reports nothing.
class ButtonTracker {
 public:
  // Feeds one sample: pressed is true while the button is down, nowMs is millis().
  // Call it often (every few ms). Returns the event this sample caused.
  ButtonEvent update(bool pressed, uint32_t nowMs);

  // Returns the debounced level: true while the button is held down and the press is stable.
  bool isDown() const { return stable_; }

  // True from the first contact, through any bounce, until the release has settled.
  // Pausing on this, not isDown(), keeps the click's jolt out of the tamper check.
  bool isBusy(uint32_t nowMs) const {
    return raw_ || stable_ || nowMs - rawSinceMs_ < kDebounceMs;
  }

 private:
  static const uint32_t kDebounceMs = 30;
  static const uint32_t kHoldMs = 3000;
  bool raw_ = false;           // latest level seen, before debouncing
  bool stable_ = false;        // debounced level
  bool holdReported_ = false;  // LongHold already sent for the current press
  uint32_t rawSinceMs_ = 0;    // when raw_ last changed
  uint32_t pressedAtMs_ = 0;   // when the debounced press began
};

#endif
