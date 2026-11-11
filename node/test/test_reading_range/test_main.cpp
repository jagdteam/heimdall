// Host-side tests for rangeCheckedValue and the BMP280 limits (run with: pio test -e native).
#include <math.h>
#include <unity.h>

#include "reading_range.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// A normal indoor pressure passes through unchanged.
void test_value_in_range_is_kept() {
  TEST_ASSERT_EQUAL_FLOAT(1011.5f, rangeCheckedValue(1011.5f, kBmp280MinHpa, kBmp280MaxHpa));
}

// Both limits count as in range.
void test_limits_are_kept() {
  TEST_ASSERT_EQUAL_FLOAT(kBmp280MinHpa, rangeCheckedValue(kBmp280MinHpa, kBmp280MinHpa, kBmp280MaxHpa));
  TEST_ASSERT_EQUAL_FLOAT(kBmp280MaxHpa, rangeCheckedValue(kBmp280MaxHpa, kBmp280MinHpa, kBmp280MaxHpa));
}

// A pressure below what the BMP280 can measure becomes NAN.
void test_below_range_gives_nan() {
  TEST_ASSERT_TRUE(isnan(rangeCheckedValue(0.0f, kBmp280MinHpa, kBmp280MaxHpa)));
}

// A temperature above what the BMP280 can measure becomes NAN.
void test_above_range_gives_nan() {
  TEST_ASSERT_TRUE(isnan(rangeCheckedValue(180.0f, kBmp280MinC, kBmp280MaxC)));
}

// A NAN reading stays NAN.
void test_nan_stays_nan() {
  TEST_ASSERT_TRUE(isnan(rangeCheckedValue(NAN, kBmp280MinC, kBmp280MaxC)));
}

// An infinite reading becomes NAN.
void test_infinity_gives_nan() {
  TEST_ASSERT_TRUE(isnan(rangeCheckedValue(INFINITY, kBmp280MinHpa, kBmp280MaxHpa)));
  TEST_ASSERT_TRUE(isnan(rangeCheckedValue(-INFINITY, kBmp280MinC, kBmp280MaxC)));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_value_in_range_is_kept);
  RUN_TEST(test_limits_are_kept);
  RUN_TEST(test_below_range_gives_nan);
  RUN_TEST(test_above_range_gives_nan);
  RUN_TEST(test_nan_stays_nan);
  RUN_TEST(test_infinity_gives_nan);
  return UNITY_END();
}
