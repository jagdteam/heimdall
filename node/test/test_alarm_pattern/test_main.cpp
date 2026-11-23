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

// Beeps sound for 30 s (75 beeps), then it stays quiet.
void test_beeps_for_30_seconds() {
  AlarmPattern pattern;
  pattern.start(0);
  int beeps = 0;
  bool wasOn = false;
  for (uint32_t t = 0; t < 40000; ++t) {
    bool on = pattern.toneOn(t);
    if (on && !wasOn) ++beeps;
    wasOn = on;
  }
  TEST_ASSERT_EQUAL(75, beeps);
  AlarmPattern edge;  // the edges, in time order: the pattern stops itself once the 30 s are over
  edge.start(0);
  TEST_ASSERT_TRUE(edge.toneOn(29600));   // inside the last beep (29600 to 29800)
  TEST_ASSERT_FALSE(edge.toneOn(29800));  // after the last beep
  TEST_ASSERT_FALSE(edge.toneOn(30000));
  TEST_ASSERT_FALSE(edge.toneOn(35000));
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

// start() again restarts the 30 s of beeps from the new time.
void test_start_again_restarts() {
  AlarmPattern pattern;
  pattern.start(0);
  TEST_ASSERT_FALSE(pattern.toneOn(31000));
  pattern.start(32000);
  TEST_ASSERT_TRUE(pattern.toneOn(32000));
  TEST_ASSERT_FALSE(pattern.toneOn(32200));
  TEST_ASSERT_TRUE(pattern.toneOn(32400));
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
  TEST_ASSERT_FALSE(pattern.toneOn(1800));  // start + 1900, in a gap
}

// Once the 30 s are over the pattern stays quiet for good, even when millis() wraps 49.7 days later and
// the time since start() looks small again.
void test_quiet_after_the_beeps_even_across_a_wrap() {
  AlarmPattern pattern;
  pattern.start(0);
  TEST_ASSERT_FALSE(pattern.toneOn(31000));
  TEST_ASSERT_FALSE(pattern.toneOn(100));  // millis() wrapped: 100 ms after start again, as far as the math knows
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_silent_before_start);
  RUN_TEST(test_beep_on_then_gap);
  RUN_TEST(test_beeps_for_30_seconds);
  RUN_TEST(test_stop_silences);
  RUN_TEST(test_start_again_restarts);
  RUN_TEST(test_wraps_across_millis_rollover);
  RUN_TEST(test_quiet_after_the_beeps_even_across_a_wrap);
  return UNITY_END();
}
