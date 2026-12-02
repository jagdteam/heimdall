// Host-side tests for the reading schedule: when a reading is taken and how the last time
// moves, including phase, resync and millis() wraparound (run with: pio test -e native).
#include <unity.h>

#include "reading_timer.h"

const uint32_t kInterval = 5000;

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// The first reading (last still 0) is taken at once and sets last to now.
void test_first_reading_is_taken() {
  uint32_t last = 0;
  TEST_ASSERT_TRUE(takeReadingSlot(1234, kInterval, false, last));
  TEST_ASSERT_EQUAL_UINT32(1234, last);
}

// A due reading is taken even inside the interval, and last becomes now.
void test_due_forces_a_reading() {
  uint32_t last = 10000;
  TEST_ASSERT_TRUE(takeReadingSlot(12000, kInterval, true, last));
  TEST_ASSERT_EQUAL_UINT32(12000, last);
}

// Before the interval has passed nothing is taken and last stays.
void test_not_taken_before_interval() {
  uint32_t last = 10000;
  TEST_ASSERT_FALSE(takeReadingSlot(14999, kInterval, false, last));
  TEST_ASSERT_EQUAL_UINT32(10000, last);
}

// At exactly the interval the reading is taken and last moves on by one interval.
void test_taken_at_exactly_interval() {
  uint32_t last = 10000;
  TEST_ASSERT_TRUE(takeReadingSlot(15000, kInterval, false, last));
  TEST_ASSERT_EQUAL_UINT32(15000, last);
}

// A reading 7 ms late keeps its phase: last advances by exactly 5000, and the next one is
// due at the old phase, not 7 ms later.
void test_late_reading_keeps_phase() {
  uint32_t last = 10000;
  TEST_ASSERT_TRUE(takeReadingSlot(15007, kInterval, false, last));
  TEST_ASSERT_EQUAL_UINT32(15000, last);
  TEST_ASSERT_FALSE(takeReadingSlot(19999, kInterval, false, last));
  TEST_ASSERT_TRUE(takeReadingSlot(20000, kInterval, false, last));
  TEST_ASSERT_EQUAL_UINT32(20000, last);
}

// 1000 slots, each 3 ms late, show no accumulated drift.
void test_no_drift_over_many_slots() {
  uint32_t start = 1000;
  uint32_t last = start;
  for (uint32_t n = 1; n <= 1000; n++) {
    uint32_t now = start + n * kInterval + 3;
    TEST_ASSERT_FALSE(takeReadingSlot(now - 10, kInterval, false, last));
    TEST_ASSERT_TRUE(takeReadingSlot(now, kInterval, false, last));
    TEST_ASSERT_EQUAL_UINT32(start + n * kInterval, last);
  }
}

// A loop more than one interval late resyncs to now, with no burst of catch-up readings.
void test_far_behind_resyncs_without_burst() {
  uint32_t last = 10000;
  TEST_ASSERT_TRUE(takeReadingSlot(23000, kInterval, false, last));
  TEST_ASSERT_EQUAL_UINT32(23000, last);
  TEST_ASSERT_FALSE(takeReadingSlot(23001, kInterval, false, last));
  TEST_ASSERT_FALSE(takeReadingSlot(27999, kInterval, false, last));
  TEST_ASSERT_TRUE(takeReadingSlot(28000, kInterval, false, last));
}

// Exactly one interval plus the lateness stays on phase; a whole extra interval resyncs.
void test_one_interval_behind_boundary() {
  uint32_t last = 10000;
  TEST_ASSERT_TRUE(takeReadingSlot(19999, kInterval, false, last));
  TEST_ASSERT_EQUAL_UINT32(15000, last);
  last = 10000;
  TEST_ASSERT_TRUE(takeReadingSlot(20000, kInterval, false, last));
  TEST_ASSERT_EQUAL_UINT32(20000, last);
}

// millis() wraps from near 0xFFFFFFFF to just past 0 without breaking the schedule.
void test_millis_wraparound() {
  uint32_t last = 0xFFFFFFFFu - 1000;  // 1001 ms before the wrap
  TEST_ASSERT_FALSE(takeReadingSlot(100, kInterval, false, last));  // 1102 ms later
  TEST_ASSERT_EQUAL_UINT32(0xFFFFFFFFu - 1000, last);
  uint32_t now = 4005;  // 5006 ms after last, 6 ms late
  TEST_ASSERT_TRUE(takeReadingSlot(now, kInterval, false, last));
  TEST_ASSERT_EQUAL_UINT32(3999, last);  // last + 5000 wrapped
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_first_reading_is_taken);
  RUN_TEST(test_due_forces_a_reading);
  RUN_TEST(test_not_taken_before_interval);
  RUN_TEST(test_taken_at_exactly_interval);
  RUN_TEST(test_late_reading_keeps_phase);
  RUN_TEST(test_no_drift_over_many_slots);
  RUN_TEST(test_far_behind_resyncs_without_burst);
  RUN_TEST(test_one_interval_behind_boundary);
  RUN_TEST(test_millis_wraparound);
  return UNITY_END();
}
