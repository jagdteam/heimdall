// Host-side tests for tiltFromVerticalDegrees (run with: pio test -e native).
#include <math.h>
#include <unity.h>

#include "tilt_math.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// Flat on the table: gravity lies along z only, so the tilt is 0.
void test_flat_board_is_zero_degrees() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 0.0f, tiltFromVerticalDegrees(0.0f, 0.0f, 9.81f));
}

// Standing on an edge: gravity lies along x only, so the tilt is 90.
void test_board_on_edge_is_ninety_degrees() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 90.0f, tiltFromVerticalDegrees(9.81f, 0.0f, 0.0f));
}

// Equal x and z: the board leans halfway, 45 degrees.
void test_equal_x_and_z_is_forty_five_degrees() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 45.0f, tiltFromVerticalDegrees(5.0f, 0.0f, 5.0f));
}

// Upside down: gravity points along minus z, so the tilt is 180.
void test_upside_down_is_one_eighty_degrees() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 180.0f, tiltFromVerticalDegrees(0.0f, 0.0f, -9.81f));
}

// Our MPU-6050 reads about 0.84 g at rest; scaling every axis must not change the angle.
void test_low_sensor_scale_gives_same_angle() {
  float fullScale = tiltFromVerticalDegrees(3.0f, 4.0f, 8.0f);
  float lowScale = tiltFromVerticalDegrees(3.0f * 0.84f, 4.0f * 0.84f, 8.0f * 0.84f);
  TEST_ASSERT_FLOAT_WITHIN(0.01f, fullScale, lowScale);
}

// Tilt toward y counts the same as tilt toward x.
void test_tilt_toward_y_matches_tilt_toward_x() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, tiltFromVerticalDegrees(5.0f, 0.0f, 5.0f),
                           tiltFromVerticalDegrees(0.0f, 5.0f, 5.0f));
}

// All axes 0 is no reading at all, so the result must be NAN, not a made-up angle.
void test_all_zero_reading_is_nan() {
  TEST_ASSERT_TRUE(isnan(tiltFromVerticalDegrees(0.0f, 0.0f, 0.0f)));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_flat_board_is_zero_degrees);
  RUN_TEST(test_board_on_edge_is_ninety_degrees);
  RUN_TEST(test_equal_x_and_z_is_forty_five_degrees);
  RUN_TEST(test_upside_down_is_one_eighty_degrees);
  RUN_TEST(test_low_sensor_scale_gives_same_angle);
  RUN_TEST(test_tilt_toward_y_matches_tilt_toward_x);
  RUN_TEST(test_all_zero_reading_is_nan);
  return UNITY_END();
}
