#include "banner_art.h"

static const char* const kBannerRows[kBannerRowCount] = {
    "██╗  ██╗███████╗██╗███╗   ███╗██████╗  █████╗ ██╗     ██╗     ",
    "██║  ██║██╔════╝██║████╗ ████║██╔══██╗██╔══██╗██║     ██║     ",
    "███████║█████╗  ██║██╔████╔██║██║  ██║███████║██║     ██║     ",
    "██╔══██║██╔══╝  ██║██║╚██╔╝██║██║  ██║██╔══██║██║     ██║     ",
    "██║  ██║███████╗██║██║ ╚═╝ ██║██████╔╝██║  ██║███████╗███████╗",
    "╚═╝  ╚═╝╚══════╝╚═╝╚═╝     ╚═╝╚═════╝ ╚═╝  ╚═╝╚══════╝╚══════╝",
};

static const int kLetterStarts[kBannerLetterCount] = {0, 8, 16, 19, 30, 38, 46, 54};

static const Rgb kColorFirst = {255, 154, 90};  // orange, first letter
static const Rgb kColorLast = {255, 94, 108};   // pink, last letter

// One glyph: 7 rows, top to bottom, the low 5 bits of each byte are the cells (bit 4 = leftmost).
struct Glyph {
  char letter;
  uint8_t rows[kGlyphHeight];
};

static const Glyph kGlyphs[] = {
    {'H', {0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11}},
    {'E', {0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F}},
    {'I', {0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x1F}},
    {'M', {0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11}},
    {'D', {0x1E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x1E}},
    {'A', {0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11}},
    {'L', {0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F}},
};

// Returns the glyph for `letter`, or nullptr when there is none.
static const Glyph* findGlyph(char letter) {
  for (const Glyph& glyph : kGlyphs) {
    if (glyph.letter == letter) {
      return &glyph;
    }
  }
  return nullptr;
}

// Returns banner row `rowIndex`, or nullptr when out of range.
const char* bannerRow(int rowIndex) {
  if (rowIndex < 0 || rowIndex >= kBannerRowCount) {
    return nullptr;
  }
  return kBannerRows[rowIndex];
}

// Returns the first cell of letter `letterIndex`, or -1 when out of range.
int letterStartColumn(int letterIndex) {
  if (letterIndex < 0 || letterIndex >= kBannerLetterCount) {
    return -1;
  }
  return kLetterStarts[letterIndex];
}

// Walks the text and counts only lead bytes (not 10xxxxxx continuation bytes) to find where
// the first `cells` characters end.
int utf8PrefixBytes(const char* text, int cells) {
  int bytes = 0;
  int seen = 0;
  while (text[bytes] != '\0') {
    bool isLeadByte = (static_cast<unsigned char>(text[bytes]) & 0xC0) != 0x80;
    if (isLeadByte) {
      if (seen == cells) {
        break;
      }
      ++seen;
    }
    ++bytes;
  }
  return bytes;
}

// Blends one color channel from `from` to `to` at step `index` of the last letter, rounded.
static uint8_t blendChannel(uint8_t from, uint8_t to, int index) {
  const int last = kBannerLetterCount - 1;
  int delta = static_cast<int>(to) - static_cast<int>(from);
  int scaled = delta * index;
  int rounded = (scaled >= 0) ? (scaled + last / 2) / last : -((-scaled + last / 2) / last);
  return static_cast<uint8_t>(static_cast<int>(from) + rounded);
}

// Returns the blended color for a letter index; indexes outside 0 to 7 are clamped.
Rgb letterColor(int letterIndex) {
  int index = letterIndex;
  if (index < 0) {
    index = 0;
  }
  if (index > kBannerLetterCount - 1) {
    index = kBannerLetterCount - 1;
  }
  return Rgb{blendChannel(kColorFirst.r, kColorLast.r, index),
             blendChannel(kColorFirst.g, kColorLast.g, index),
             blendChannel(kColorFirst.b, kColorLast.b, index)};
}

// Maps the pixel back to its glyph cell (integer divide by scale) and reads that cell's bit.
bool glyphPixel(char letter, int x, int y, int scale) {
  const Glyph* glyph = findGlyph(letter);
  if (glyph == nullptr || scale < 1 || x < 0 || y < 0) {
    return false;
  }
  int cellX = x / scale;
  int cellY = y / scale;
  if (cellX >= kGlyphWidth || cellY >= kGlyphHeight) {
    return false;
  }
  return ((glyph->rows[cellY] >> (kGlyphWidth - 1 - cellX)) & 1) != 0;
}

// Lit pixel with at least one unlit 4-neighbour; neighbours outside the box count as unlit.
bool glyphOutlinePixel(char letter, int x, int y, int scale) {
  if (!glyphPixel(letter, x, y, scale)) {
    return false;
  }
  return !glyphPixel(letter, x - 1, y, scale) || !glyphPixel(letter, x + 1, y, scale) ||
         !glyphPixel(letter, x, y - 1, scale) || !glyphPixel(letter, x, y + 1, scale);
}
