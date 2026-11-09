// Animated HEIMDALL banner for the serial monitor, drawn one letter at a time with ANSI colors.
#ifndef SERIAL_BANNER_H
#define SERIAL_BANNER_H

#include <Arduino.h>

class SerialBanner {
 public:
  // Remembers the stream to print to (normally Serial).
  explicit SerialBanner(Print& out);

  // Plays the banner: reserves 6 lines, then fills in one letter every 100 ms in its own
  // color, so the name appears to build up on screen. Needs a monitor that passes ANSI codes.
  void play();

 private:
  Print& out_;
};

#endif
