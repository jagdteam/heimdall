// Host-side tests for formatReadingValue (run with: pio test -e native).
#include <math.h>
#include <string.h>
#include <unity.h>

#include "reading_format.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// A pressure with 2 decimals keeps both decimals.
void test_two_decimals() {
  char out[16];
  formatReadingValue(1011.314f, 2, out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("1011.31", out);
}

// A tilt with 1 decimal keeps one decimal.
void test_one_decimal() {
  char out[16];
  formatReadingValue(5.5f, 1, out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("5.5", out);
}

// A temperature with 2 decimals pads a short fraction.
void test_two_decimals_on_temperature() {
  char out[16];
  formatReadingValue(26.27f, 2, out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("26.27", out);
}

// NAN means "no reading", so the text is "--", not a made-up number.
void test_nan_gives_dashes() {
  char out[16];
  formatReadingValue(NAN, 2, out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("--", out);
}

// A negative value keeps its minus sign.
void test_negative_value() {
  char out[16];
  formatReadingValue(-3.25f, 2, out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("-3.25", out);
}

// A buffer that is too small is cut short, stays NUL-terminated, and the byte after it is untouched.
void test_small_buffer_is_truncated_and_terminated() {
  char out[5 + 1];
  memset(out, 'x', sizeof(out));
  formatReadingValue(1011.314f, 2, out, 5);
  TEST_ASSERT_EQUAL_STRING("1011", out);
  TEST_ASSERT_EQUAL_CHAR('x', out[5]);
}

// NAN also fits a tiny buffer: "--" is cut to one dash plus NUL.
void test_nan_in_tiny_buffer_is_terminated() {
  char out[2 + 1];
  memset(out, 'x', sizeof(out));
  formatReadingValue(NAN, 2, out, 2);
  TEST_ASSERT_EQUAL_STRING("-", out);
  TEST_ASSERT_EQUAL_CHAR('x', out[2]);
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_two_decimals);
  RUN_TEST(test_one_decimal);
  RUN_TEST(test_two_decimals_on_temperature);
  RUN_TEST(test_nan_gives_dashes);
  RUN_TEST(test_negative_value);
  RUN_TEST(test_small_buffer_is_truncated_and_terminated);
  RUN_TEST(test_nan_in_tiny_buffer_is_terminated);
  return UNITY_END();
}
