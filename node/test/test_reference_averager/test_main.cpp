// Host-side tests for ReferenceAverager (run with: pio test -e native).
#include <unity.h>

#include "reference_averager.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// With nothing added there is no mean, and the outputs are left alone.
void test_empty_has_no_mean() {
  ReferenceAverager averager;
  float x = 7.0f, y = 8.0f, z = 9.0f;
  TEST_ASSERT_EQUAL(0, averager.count());
  TEST_ASSERT_FALSE(averager.mean(x, y, z));
  TEST_ASSERT_EQUAL_FLOAT(7.0f, x);
}

// One sample is its own mean.
void test_one_sample_is_its_own_mean() {
  ReferenceAverager averager;
  averager.add(1.0f, 2.0f, 3.0f);
  float x, y, z;
  TEST_ASSERT_TRUE(averager.mean(x, y, z));
  TEST_ASSERT_EQUAL_FLOAT(1.0f, x);
  TEST_ASSERT_EQUAL_FLOAT(2.0f, y);
  TEST_ASSERT_EQUAL_FLOAT(3.0f, z);
}

// The mean is taken per axis and count() follows the samples added.
void test_mean_is_per_axis() {
  ReferenceAverager averager;
  averager.add(0.0f, 2.0f, 4.0f);
  averager.add(2.0f, 4.0f, 8.0f);
  float x, y, z;
  TEST_ASSERT_EQUAL(2, averager.count());
  TEST_ASSERT_TRUE(averager.mean(x, y, z));
  TEST_ASSERT_FLOAT_WITHIN(0.0001f, 1.0f, x);
  TEST_ASSERT_FLOAT_WITHIN(0.0001f, 3.0f, y);
  TEST_ASSERT_FLOAT_WITHIN(0.0001f, 6.0f, z);
}

// reset() forgets every sample.
void test_reset_clears_samples() {
  ReferenceAverager averager;
  averager.add(1.0f, 1.0f, 1.0f);
  averager.reset();
  float x, y, z;
  TEST_ASSERT_EQUAL(0, averager.count());
  TEST_ASSERT_FALSE(averager.mean(x, y, z));
  averager.add(5.0f, 5.0f, 5.0f);
  TEST_ASSERT_TRUE(averager.mean(x, y, z));
  TEST_ASSERT_EQUAL_FLOAT(5.0f, x);
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_empty_has_no_mean);
  RUN_TEST(test_one_sample_is_its_own_mean);
  RUN_TEST(test_mean_is_per_axis);
  RUN_TEST(test_reset_clears_samples);
  return UNITY_END();
}
