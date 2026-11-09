// Art data and helpers for the boot banner, kept free of Arduino code so it is unit tested on the host.
#ifndef BANNER_ART_H
#define BANNER_ART_H

#include <stdint.h>

static const int kBannerRowCount = 6;       // rows of block characters in the serial banner
static const int kBannerWidth = 62;         // display cells per banner row
static const int kBannerLetterCount = 8;    // H E I M D A L L
static const int kGlyphWidth = 5;           // glyph cells across, before scaling
static const int kGlyphHeight = 7;          // glyph cells down, before scaling

// One banner row (0 to 5) as UTF-8 text; returns nullptr for an index outside 0 to 5.
// The serial banner prints these, so the art lives in one place.
const char* bannerRow(int rowIndex);

// First display cell of each letter, indexed 0 to 7; the end of letter 7 is kBannerWidth.
// Lets the serial banner print one letter at a time. Returns -1 for an index outside 0 to 7.
int letterStartColumn(int letterIndex);

// Returns how many bytes the first `cells` UTF-8 code points of `text` take.
// Needed because the banner's box characters are 3 bytes each but one cell wide.
int utf8PrefixBytes(const char* text, int cells);

// An 8-bit RGB color.
struct Rgb {
  uint8_t r, g, b;
};

// Returns the color of letter 0 to 7: a straight blend from orange (255,154,90) at the first
// letter to pink (255,94,108) at the last, rounded to the nearest value.
Rgb letterColor(int letterIndex);

// Returns true when the pixel (x, y) is lit in the 5x7 glyph of `letter` drawn at `scale`
// (each glyph cell becomes scale x scale pixels). False outside the glyph box and for any
// letter other than H, E, I, M, D, A, L.
bool glyphPixel(char letter, int x, int y, int scale);

// Returns true when the pixel is lit and at least one of its 4 neighbours is not lit,
// which gives a 1-pixel outline of the scaled glyph for the OLED's shadow effect.
bool glyphOutlinePixel(char letter, int x, int y, int scale);

#endif
