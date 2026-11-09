// Animated HEIMDALL splash for the SSD1306 OLED, drawn one pixel-letter at a time.
#ifndef OLED_SPLASH_H
#define OLED_SPLASH_H

#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <SPI.h>

class OledSplash {
 public:
  // Sets up the display driver on the SPI pins from pins.h; does not talk to the screen yet.
  OledSplash();

  // Starts the screen; returns false when it does not answer, so the caller can skip the splash.
  bool begin();

  // Draws the 8 letters one by one with a shadow outline, holds the result, then clears the screen.
  void play();

 private:
  Adafruit_SSD1306 display_;
};

#endif
