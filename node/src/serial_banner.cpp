#include "serial_banner.h"

#include "banner_art.h"

static const uint32_t kLetterDelayMs = 100;  // pause between letters

// Stores the output stream so the banner can be played to any Print target.
SerialBanner::SerialBanner(Print& out) : out_(out) {}

// Prints one letter's segment of one banner row at its column, in the letter's color.
// Cursor-right is skipped at column 0 because "\x1b[0C" would still move one cell.
static void printLetterRow(Print& out, int letterIndex, int rowIndex) {
  const char* row = bannerRow(rowIndex);
  int startCell = letterStartColumn(letterIndex);
  int endCell = (letterIndex + 1 < kBannerLetterCount) ? letterStartColumn(letterIndex + 1)
                                                       : kBannerWidth;
  int startByte = utf8PrefixBytes(row, startCell);
  int endByte = utf8PrefixBytes(row, endCell);
  Rgb color = letterColor(letterIndex);

  if (startCell > 0) {
    out.printf("\x1b[%dC", startCell);
  }
  out.printf("\x1b[38;2;%u;%u;%um", color.r, color.g, color.b);
  out.write(reinterpret_cast<const uint8_t*>(row + startByte), endByte - startByte);
  out.print("\r\n");
}

// Reserves the banner area, then for each letter jumps back to the top and draws just that
// letter, so each pass adds one colored letter to the right of the last.
void SerialBanner::play() {
  for (int i = 0; i < kBannerRowCount; ++i) {
    out_.print("\r\n");
  }
  for (int letter = 0; letter < kBannerLetterCount; ++letter) {
    out_.printf("\x1b[%dF", kBannerRowCount);  // back up to the top of the banner
    for (int row = 0; row < kBannerRowCount; ++row) {
      printLetterRow(out_, letter, row);
    }
    delay(kLetterDelayMs);
  }
  out_.print("\x1b[0m\r\n");
}
