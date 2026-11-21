// SSD1306 OLED: the animated HEIMDALL splash at boot, then the live pressure, temperature, REF line and arm status.
#ifndef OLED_DISPLAY_H
#define OLED_DISPLAY_H

#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <SPI.h>

class OledDisplay {
 public:
  // Sets up the display driver on the SPI pins from pins.h; does not talk to the screen yet.
  OledDisplay();

  // Starts the screen. Returns false only when there is no memory for the screen buffer: the
  // OLED is on SPI, which has no reply, so an unplugged screen still returns true and stays blank.
  bool begin();

  // Draws the 8 letters one by one with a shadow outline, holds the result, then clears the screen.
  void playSplash();

  // Redraws the screen with four big lines: pressure (hPa), temperature (C), the REF line (REF OK,
  // the server's state, or NO ACK) and the status word (UNARMED, ARMING, ARMED, TAMPER, ...).
  // A NAN value shows as "--". Tilt is on the serial line only.
  void showReading(float pressureHpa, float temperatureC, const char* refLine, const char* status);

 private:
  Adafruit_SSD1306 display_;
};

#endif
