// Host-side tests for the boot banner art (run with: pio test -e native).
#include <string.h>
#include <unity.h>

#include "banner_art.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// Counts the UTF-8 code points in text by skipping continuation bytes (10xxxxxx).
static int countCodePoints(const char* text) {
  int count = 0;
  for (const char* p = text; *p != '\0'; ++p) {
    if ((static_cast<unsigned char>(*p) & 0xC0) != 0x80) {
      ++count;
    }
  }
  return count;
}

// The banner has 6 rows.
void test_banner_has_six_rows() {
  TEST_ASSERT_EQUAL_INT(6, kBannerRowCount);
  for (int row = 0; row < 6; ++row) {
    TEST_ASSERT_NOT_NULL(bannerRow(row));
  }
  TEST_ASSERT_NULL(bannerRow(6));
}

// Every row is exactly 62 cells wide, or the letters would not line up.
void test_every_row_is_62_code_points() {
  for (int row = 0; row < 6; ++row) {
    TEST_ASSERT_EQUAL_INT(62, countCodePoints(bannerRow(row)));
  }
}

// Row 0 starts with two 3-byte block characters, so 2 cells are 6 bytes and 0 cells are 0 bytes.
void test_utf8_prefix_bytes_counts_whole_characters() {
  TEST_ASSERT_EQUAL_INT(6, utf8PrefixBytes(bannerRow(0), 2));
  TEST_ASSERT_EQUAL_INT(0, utf8PrefixBytes(bannerRow(0), 0));
}

// Letters go left to right and the last one ends at the banner's full width.
void test_letter_starts_ascend_and_end_at_62() {
  TEST_ASSERT_EQUAL_INT(0, letterStartColumn(0));
  for (int i = 1; i < 8; ++i) {
    TEST_ASSERT_TRUE(letterStartColumn(i) > letterStartColumn(i - 1));
  }
  TEST_ASSERT_TRUE(letterStartColumn(7) < 62);
  TEST_ASSERT_EQUAL_INT(62, kBannerWidth);
  TEST_ASSERT_EQUAL_INT(54, letterStartColumn(7));
}

// The first and last letters get the two endpoint colors exactly.
void test_letter_color_endpoints() {
  Rgb first = letterColor(0);
  Rgb last = letterColor(7);
  TEST_ASSERT_EQUAL_UINT8(255, first.r);
  TEST_ASSERT_EQUAL_UINT8(154, first.g);
  TEST_ASSERT_EQUAL_UINT8(90, first.b);
  TEST_ASSERT_EQUAL_UINT8(255, last.r);
  TEST_ASSERT_EQUAL_UINT8(94, last.g);
  TEST_ASSERT_EQUAL_UINT8(108, last.b);
}

// A middle letter sits between the endpoints (green falls from 154 to 94).
void test_letter_color_middle_is_between() {
  Rgb middle = letterColor(3);
  TEST_ASSERT_TRUE(middle.g < 154);
  TEST_ASSERT_TRUE(middle.g > 94);
}

// H at scale 2: glyph cell (0,0) is lit, so pixels (0,0) and (1,1) are lit; cell (1,0) is dark.
void test_glyph_pixel_lit_and_dark() {
  TEST_ASSERT_TRUE(glyphPixel('H', 0, 0, 2));
  TEST_ASSERT_TRUE(glyphPixel('H', 1, 1, 2));
  TEST_ASSERT_FALSE(glyphPixel('H', 2, 0, 2));
}

// Letters we have no glyph for, and pixels outside the 10x14 box, are never lit.
void test_glyph_pixel_unknown_and_out_of_box() {
  TEST_ASSERT_FALSE(glyphPixel('Z', 0, 0, 2));
  TEST_ASSERT_FALSE(glyphPixel('H', -1, 0, 2));
  TEST_ASSERT_FALSE(glyphPixel('H', 0, -1, 2));
  TEST_ASSERT_FALSE(glyphPixel('H', 10, 0, 2));
  TEST_ASSERT_FALSE(glyphPixel('H', 0, 14, 2));
}

// H at scale 3: the left stem is 3 pixels wide, so (0,0) is on the edge (outline) and (1,1) has
// all four neighbours lit (interior, not outline).
void test_outline_edge_true_and_interior_false() {
  TEST_ASSERT_TRUE(glyphOutlinePixel('H', 0, 0, 3));
  TEST_ASSERT_FALSE(glyphOutlinePixel('H', 1, 1, 3));
}

// H at scale 2: the crossbar is only 2 pixels thick, so its middle pixel (4,6) has a dark
// neighbour above (4,5) and is therefore an outline pixel, not interior.
void test_outline_thin_crossbar_is_outline() {
  TEST_ASSERT_TRUE(glyphPixel('H', 4, 6, 2));
  TEST_ASSERT_TRUE(glyphOutlinePixel('H', 4, 6, 2));
}

// A dark pixel is never an outline pixel.
void test_outline_dark_pixel_is_false() {
  TEST_ASSERT_FALSE(glyphOutlinePixel('H', 2, 0, 2));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_banner_has_six_rows);
  RUN_TEST(test_every_row_is_62_code_points);
  RUN_TEST(test_utf8_prefix_bytes_counts_whole_characters);
  RUN_TEST(test_letter_starts_ascend_and_end_at_62);
  RUN_TEST(test_letter_color_endpoints);
  RUN_TEST(test_letter_color_middle_is_between);
  RUN_TEST(test_glyph_pixel_lit_and_dark);
  RUN_TEST(test_glyph_pixel_unknown_and_out_of_box);
  RUN_TEST(test_outline_edge_true_and_interior_false);
  RUN_TEST(test_outline_thin_crossbar_is_outline);
  RUN_TEST(test_outline_dark_pixel_is_false);
  return UNITY_END();
}
