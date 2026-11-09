#include "oled_splash.h"

#include "banner_art.h"
#include "pins.h"

static const int kScreenWidth = 128;
static const int kScreenHeight = 64;
static const int kScale = 2;               // glyph cells become 2x2 pixels, so a glyph is 10x14
static const int kLetterPitch = 16;        // pixels from one letter's left edge to the next
static const int kOriginX = 2;             // left edge of the first letter
static const int kOriginY = 24;            // top edge of the letters
static const int kShadowOffset = 3;        // outline shadow sits 3 px down and right
static const uint32_t kLetterDelayMs = 100;
static const uint32_t kHoldMs = 2000;
static const char kLetters[] = "HEIMDALL";

// Builds the driver for a 128x64 screen on hardware SPI with the DC, reset and CS pins from pins.h.
OledSplash::OledSplash()
    : display_(kScreenWidth, kScreenHeight, &SPI, PIN_OLED_DC, PIN_OLED_RES, PIN_OLED_CS) {}

// Powers the screen from its own charge pump (SWITCHCAPVCC) and reports whether it answered.
bool OledSplash::begin() {
  return display_.begin(SSD1306_SWITCHCAPVCC);
}

// Returns true when the pixel, or any pixel within 1 px of it, is lit in the glyph.
// Used to paint a black margin around a glyph so it stands clear of its shadow.
static bool glyphPixelGrown(char letter, int x, int y) {
  for (int dy = -1; dy <= 1; ++dy) {
    for (int dx = -1; dx <= 1; ++dx) {
      if (glyphPixel(letter, x + dx, y + dy, kScale)) {
        return true;
      }
    }
  }
  return false;
}

// Draws one letter at left edge `left`: shadow outline, black gap, then the white glyph on top.
static void drawLetter(Adafruit_SSD1306& display, char letter, int left) {
  const int width = kGlyphWidth * kScale;
  const int height = kGlyphHeight * kScale;
  for (int y = -1; y <= height; ++y) {
    for (int x = -1; x <= width; ++x) {
      if (glyphOutlinePixel(letter, x, y, kScale)) {
        display.drawPixel(left + x + kShadowOffset, kOriginY + y + kShadowOffset, SSD1306_WHITE);
      }
    }
  }
  for (int y = -1; y <= height; ++y) {
    for (int x = -1; x <= width; ++x) {
      if (glyphPixelGrown(letter, x, y)) {
        display.drawPixel(left + x, kOriginY + y, SSD1306_BLACK);
      }
    }
  }
  for (int y = 0; y < height; ++y) {
    for (int x = 0; x < width; ++x) {
      if (glyphPixel(letter, x, y, kScale)) {
        display.drawPixel(left + x, kOriginY + y, SSD1306_WHITE);
      }
    }
  }
}

// Clears the buffer, shows each letter in turn, holds the finished splash, then blanks the screen.
void OledSplash::play() {
  display_.clearDisplay();
  display_.display();
  for (int i = 0; i < kBannerLetterCount; ++i) {
    drawLetter(display_, kLetters[i], kOriginX + i * kLetterPitch);
    display_.display();
    delay(kLetterDelayMs);
  }
  delay(kHoldMs);
  display_.clearDisplay();
  display_.display();
}
