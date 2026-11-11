// Host-side tests for TamperDetector (run with: pio test -e native).
#include <math.h>
#include <unity.h>

#include "tamper_detector.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// Feeds `count` samples of the same angle with no jolt; returns true if any of them tripped.
static bool feedAngle(TamperDetector& detector, float angle, int count) {
  bool tripped = false;
  for (int i = 0; i < count; ++i) {
    tripped = detector.update(angle, 0.0f) || tripped;
  }
  return tripped;
}

// The hold length is 25 samples: 0.5 s at one sample every 20 ms.
void test_hold_value() {
  TEST_ASSERT_EQUAL(25, kTiltHoldSamples);
}

// One wild sample (a button shake) is not tamper.
void test_one_sample_spike_does_not_trip() {
  TamperDetector detector;
  TEST_ASSERT_FALSE(detector.update(69.0f, 0.0f));
  TEST_ASSERT_FALSE(feedAngle(detector, 0.0f, 100));
}

// 25 samples over the limit in a row trip on the 25th, not before.
void test_25_consecutive_trip_on_the_25th() {
  TamperDetector detector;
  TEST_ASSERT_FALSE(feedAngle(detector, 6.0f, kTiltHoldSamples - 1));
  TEST_ASSERT_TRUE(detector.update(6.0f, 0.0f));
}

// A sample at or under the limit restarts the count.
void test_a_good_sample_restarts_the_count() {
  TamperDetector detector;
  TEST_ASSERT_FALSE(feedAngle(detector, 6.0f, 24));
  TEST_ASSERT_FALSE(detector.update(kTamperTiltDegrees, 0.0f));
  TEST_ASSERT_FALSE(feedAngle(detector, 6.0f, 24));
}

// A jolt over the limit trips at once.
void test_jolt_trips_on_the_first_sample() {
  TamperDetector detector;
  TEST_ASSERT_TRUE(detector.update(0.0f, 0.6f));
}

// A jolt exactly at the limit does not trip.
void test_jolt_at_the_limit_does_not_trip() {
  TamperDetector detector;
  TEST_ASSERT_FALSE(detector.update(0.0f, kTamperJoltG));
}

// An unknown angle never trips by itself, and it restarts the count.
void test_nan_angle_never_trips() {
  TamperDetector detector;
  TEST_ASSERT_FALSE(feedAngle(detector, NAN, 100));
  TEST_ASSERT_FALSE(feedAngle(detector, 6.0f, 24));
  TEST_ASSERT_FALSE(detector.update(NAN, 0.0f));
  TEST_ASSERT_FALSE(feedAngle(detector, 6.0f, 24));
}

// reset() clears the count.
void test_reset_clears_the_count() {
  TamperDetector detector;
  TEST_ASSERT_FALSE(feedAngle(detector, 6.0f, 24));
  detector.reset();
  TEST_ASSERT_FALSE(detector.update(6.0f, 0.0f));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_hold_value);
  RUN_TEST(test_one_sample_spike_does_not_trip);
  RUN_TEST(test_25_consecutive_trip_on_the_25th);
  RUN_TEST(test_a_good_sample_restarts_the_count);
  RUN_TEST(test_jolt_trips_on_the_first_sample);
  RUN_TEST(test_jolt_at_the_limit_does_not_trip);
  RUN_TEST(test_nan_angle_never_trips);
  RUN_TEST(test_reset_clears_the_count);
  return UNITY_END();
}
