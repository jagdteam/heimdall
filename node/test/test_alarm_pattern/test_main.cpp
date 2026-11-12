// Host-side tests for AlarmPattern (run with: pio test -e native).
#include <stdint.h>
#include <unity.h>

#include "alarm_pattern.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// Before start() the pattern is silent.
void test_silent_before_start() {
  AlarmPattern pattern;
  TEST_ASSERT_FALSE(pattern.toneOn(0));
  TEST_ASSERT_FALSE(pattern.toneOn(100));
}

// Each beep is on during its first 200 ms and off during the 200 ms gap after it.
void test_beep_on_then_gap() {
  AlarmPattern pattern;
  pattern.start(1000);
  TEST_ASSERT_TRUE(pattern.toneOn(1000));
  TEST_ASSERT_TRUE(pattern.toneOn(1199));
  TEST_ASSERT_FALSE(pattern.toneOn(1200));
  TEST_ASSERT_FALSE(pattern.toneOn(1399));
  TEST_ASSERT_TRUE(pattern.toneOn(1400));
  TEST_ASSERT_TRUE(pattern.toneOn(1599));
  TEST_ASSERT_FALSE(pattern.toneOn(1600));
}

// Exactly 5 beeps sound, then it stays quiet.
void test_exactly_five_beeps() {
  AlarmPattern pattern;
  pattern.start(0);
  int beeps = 0;
  bool wasOn = false;
  for (uint32_t t = 0; t < 10000; ++t) {
    bool on = pattern.toneOn(t);
    if (on && !wasOn) ++beeps;
    wasOn = on;
  }
  TEST_ASSERT_EQUAL(5, beeps);
  TEST_ASSERT_TRUE(pattern.toneOn(1600));   // inside the 5th beep (1600 to 1800)
  TEST_ASSERT_FALSE(pattern.toneOn(1800));  // after the 5th beep
  TEST_ASSERT_FALSE(pattern.toneOn(5000));
}

// stop() silences at once, even mid-beep.
void test_stop_silences() {
  AlarmPattern pattern;
  pattern.start(0);
  TEST_ASSERT_TRUE(pattern.toneOn(50));
  pattern.stop();
  TEST_ASSERT_FALSE(pattern.toneOn(60));
  TEST_ASSERT_FALSE(pattern.toneOn(400));
}

// start() again restarts the 5 beeps from the new time.
void test_start_again_restarts() {
  AlarmPattern pattern;
  pattern.start(0);
  TEST_ASSERT_FALSE(pattern.toneOn(5000));
  pattern.start(6000);
  TEST_ASSERT_TRUE(pattern.toneOn(6000));
  TEST_ASSERT_FALSE(pattern.toneOn(6200));
  TEST_ASSERT_TRUE(pattern.toneOn(6400));
}

// A start just before millis() wraps still gives the same pattern across 0xFFFFFFFF.
void test_wraps_across_millis_rollover() {
  AlarmPattern pattern;
  uint32_t start = 0xFFFFFFFFu - 99;  // 100 ms before the wrap
  pattern.start(start);
  TEST_ASSERT_TRUE(pattern.toneOn(start + 50));
  TEST_ASSERT_TRUE(pattern.toneOn(0xFFFFFFFFu));
  TEST_ASSERT_TRUE(pattern.toneOn(99));    // start + 199
  TEST_ASSERT_FALSE(pattern.toneOn(100));  // start + 200
  TEST_ASSERT_TRUE(pattern.toneOn(300));   // start + 400
  TEST_ASSERT_FALSE(pattern.toneOn(1800));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_silent_before_start);
  RUN_TEST(test_beep_on_then_gap);
  RUN_TEST(test_exactly_five_beeps);
  RUN_TEST(test_stop_silences);
  RUN_TEST(test_start_again_restarts);
  RUN_TEST(test_wraps_across_millis_rollover);
  return UNITY_END();
}
