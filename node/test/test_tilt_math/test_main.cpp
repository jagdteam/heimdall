// Host-side tests for the tilt, jolt and tamper math (run with: pio test -e native).
#include <math.h>
#include <unity.h>

#include "tilt_math.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// The same vector twice is no change at all: 0 degrees.
void test_same_vector_is_zero_degrees() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 0.0f, angleBetweenDegrees(0, 0, 9.81f, 0, 0, 9.81f));
}

// Gravity along z against gravity along x: a quarter turn, 90 degrees.
void test_z_against_x_is_ninety_degrees() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 90.0f, angleBetweenDegrees(0, 0, 9.81f, 9.81f, 0, 0));
}

// Gravity flipped: 180 degrees.
void test_opposite_vectors_are_one_eighty_degrees() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 180.0f, angleBetweenDegrees(0, 0, 9.81f, 0, 0, -9.81f));
}

// Equal x and z against z: 45 degrees.
void test_equal_x_and_z_is_forty_five_degrees() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 45.0f, angleBetweenDegrees(5, 0, 5, 0, 0, 5));
}

// Our MPU-6050 reads about 0.84 g at rest; scaling one vector must not change the angle.
void test_angle_ignores_scale() {
  float full = angleBetweenDegrees(3, 4, 8, 1, 1, 9);
  float scaled = angleBetweenDegrees(3 * 0.84f, 4 * 0.84f, 8 * 0.84f, 1, 1, 9);
  TEST_ASSERT_FLOAT_WITHIN(0.01f, full, scaled);
}

// Rounding can push the cosine just past 1; the angle must be near 0, not NAN.
void test_angle_of_equal_vectors_is_not_nan() {
  float angle = angleBetweenDegrees(0.1f, 0.2f, 0.3f, 0.1f, 0.2f, 0.3f);
  TEST_ASSERT_FALSE(isnan(angle));
  TEST_ASSERT_FLOAT_WITHIN(0.1f, 0.0f, angle);
}

// A zero vector has no direction, in either position.
void test_zero_vector_gives_nan() {
  TEST_ASSERT_TRUE(isnan(angleBetweenDegrees(0, 0, 0, 0, 0, 1)));
  TEST_ASSERT_TRUE(isnan(angleBetweenDegrees(0, 0, 1, 0, 0, 0)));
}

// Same magnitude as at arming: no jolt.
void test_jolt_is_zero_at_reference_magnitude() {
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 0.0f, joltG(0, 0, 0.84f, 0.84f));
}

// 0.84 g at rest, then 1.26 g: 50 percent above the reference, so 0.5.
void test_jolt_is_relative_to_reference() {
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 0.5f, joltG(0, 0, 1.26f, 0.84f));
}

// A drop below the reference counts the same as a rise.
void test_jolt_counts_a_drop_too() {
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 0.5f, joltG(0, 0, 0.42f, 0.84f));
}

// The jolt depends on the size of the vector, not its direction.
void test_jolt_ignores_direction() {
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 0.0f, joltG(0.84f, 0, 0, 0.84f));
}

// A reference of 0 or less cannot be used.
void test_jolt_with_bad_reference_is_nan() {
  TEST_ASSERT_TRUE(isnan(joltG(0, 0, 1, 0)));
  TEST_ASSERT_TRUE(isnan(joltG(0, 0, 1, -1)));
}

// Exactly at a threshold is not tamper.
void test_exactly_at_threshold_is_not_tamper() {
  TEST_ASSERT_FALSE(isTampered(kTamperTiltDegrees, 0.0f));
  TEST_ASSERT_FALSE(isTampered(0.0f, kTamperJoltG));
}

// The thresholds are the numbers the owner chose.
void test_threshold_values() {
  TEST_ASSERT_EQUAL_FLOAT(5.0f, kTamperTiltDegrees);
  TEST_ASSERT_EQUAL_FLOAT(0.5f, kTamperJoltG);
}

// Past either threshold is tamper.
void test_past_either_threshold_is_tamper() {
  TEST_ASSERT_TRUE(isTampered(5.01f, 0.0f));
  TEST_ASSERT_TRUE(isTampered(0.0f, 0.51f));
}

// Small tilt and small jolt are just noise.
void test_small_values_are_not_tamper() {
  TEST_ASSERT_FALSE(isTampered(0.8f, 0.05f));
}

// An unknown (NAN) value is never tamper by itself; the other value still counts.
void test_nan_is_not_tamper() {
  TEST_ASSERT_FALSE(isTampered(NAN, NAN));
  TEST_ASSERT_FALSE(isTampered(NAN, 0.0f));
  TEST_ASSERT_TRUE(isTampered(NAN, 0.6f));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_same_vector_is_zero_degrees);
  RUN_TEST(test_z_against_x_is_ninety_degrees);
  RUN_TEST(test_opposite_vectors_are_one_eighty_degrees);
  RUN_TEST(test_equal_x_and_z_is_forty_five_degrees);
  RUN_TEST(test_angle_ignores_scale);
  RUN_TEST(test_angle_of_equal_vectors_is_not_nan);
  RUN_TEST(test_zero_vector_gives_nan);
  RUN_TEST(test_jolt_is_zero_at_reference_magnitude);
  RUN_TEST(test_jolt_is_relative_to_reference);
  RUN_TEST(test_jolt_counts_a_drop_too);
  RUN_TEST(test_jolt_ignores_direction);
  RUN_TEST(test_jolt_with_bad_reference_is_nan);
  RUN_TEST(test_exactly_at_threshold_is_not_tamper);
  RUN_TEST(test_threshold_values);
  RUN_TEST(test_past_either_threshold_is_tamper);
  RUN_TEST(test_small_values_are_not_tamper);
  RUN_TEST(test_nan_is_not_tamper);
  return UNITY_END();
}
