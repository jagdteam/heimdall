#include "oled_display.h"

#include <string.h>

#include "banner_art.h"
#include "pins.h"
#include "reading_format.h"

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
static const int kRowTops[4] = {0, 16, 32, 48};  // top edge of the pressure, temperature, REF, status rows
static const int kValueRightX = 104;         // the big value ends at this x
static const int kUnitX = 108;               // the small unit starts at this x
static const int kBigCharWidth = 12;         // text size 2: 12x16 px per character
static const int kBigCharHeight = 16;
static const int kSmallCharHeight = 8;       // text size 1: 6x8 px per character

// Builds the driver for a 128x64 screen on hardware SPI with the DC, reset and CS pins from pins.h.
OledDisplay::OledDisplay()
    : display_(kScreenWidth, kScreenHeight, &SPI, PIN_OLED_DC, PIN_OLED_RES, PIN_OLED_CS) {}

// Powers the screen from its own charge pump (SWITCHCAPVCC). The library returns false only when
// it cannot allocate the screen buffer; SPI gives no reply, so a missing screen is not detected.
bool OledDisplay::begin() {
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
void OledDisplay::playSplash() {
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

// Draws one row: small label at the left, big value ending at kValueRightX, small unit after it.
// The small texts sit level with the middle of the big value.
static void drawRow(Adafruit_SSD1306& display, int top, const char* label, float value,
                    int decimals, const char* unit) {
  char text[16];
  formatReadingValue(value, decimals, text, sizeof(text));
  const int smallTop = top + (kBigCharHeight - kSmallCharHeight) / 2;
  display.setTextSize(1);
  display.setCursor(0, smallTop);
  display.print(label);
  display.setCursor(kUnitX, smallTop);
  display.print(unit);
  display.setTextSize(2);
  display.setCursor(kValueRightX - static_cast<int>(strlen(text)) * kBigCharWidth, top);
  display.print(text);
}

// Clears the buffer, draws the four rows (pressure, temperature, REF line, status) and sends it to the screen.
void OledDisplay::showReading(float pressureHpa, float temperatureC, const char* refLine,
                              const char* status) {
  display_.clearDisplay();
  display_.setTextColor(SSD1306_WHITE);
  display_.setTextWrap(false);  // a long value must not wrap onto the next row
  drawRow(display_, kRowTops[0], "P", pressureHpa, 2, "hPa");
  drawRow(display_, kRowTops[1], "T", temperatureC, 2, "C");
  display_.setTextSize(2);
  display_.setCursor(0, kRowTops[2]);  // the REF line in big letters
  display_.print(refLine);
  display_.setCursor(0, kRowTops[3]);  // status word in big letters across the bottom row
  display_.print(status);
  display_.display();
}
