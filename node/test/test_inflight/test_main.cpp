// Host-side tests for InFlight (run with: pio test -e native).
#include <stdint.h>
#include <unity.h>

#include "inflight.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// A new slot is free; start makes it busy.
void test_start_makes_busy() {
  InFlight f;
  TEST_ASSERT_FALSE(f.busy());
  f.start(7, 1000);
  TEST_ASSERT_TRUE(f.busy());
}

// An ack with another id changes nothing.
void test_wrong_id_ack_ignored() {
  InFlight f;
  f.start(7, 1000);
  TEST_ASSERT_FALSE(f.acked(8));
  TEST_ASSERT_TRUE(f.busy());
}

// An ack with the right id frees the slot.
void test_right_id_ack_frees() {
  InFlight f;
  f.start(7, 1000);
  TEST_ASSERT_TRUE(f.acked(7));
  TEST_ASSERT_FALSE(f.busy());
}

// An outbox drop with the right id frees the slot; a wrong id does not.
void test_dropped_frees() {
  InFlight f;
  f.start(7, 1000);
  TEST_ASSERT_FALSE(f.dropped(9));
  TEST_ASSERT_TRUE(f.busy());
  TEST_ASSERT_TRUE(f.dropped(7));
  TEST_ASSERT_FALSE(f.busy());
}

// The timeout is 35000 ms: 34999 no, 35000 yes and frees the slot.
void test_timeout_edge() {
  InFlight f;
  f.start(7, 1000);
  TEST_ASSERT_FALSE(f.timedOut(35999));
  TEST_ASSERT_TRUE(f.busy());
  TEST_ASSERT_TRUE(f.timedOut(36000));
  TEST_ASSERT_FALSE(f.busy());
}

// A free slot never times out.
void test_free_slot_never_times_out() {
  InFlight f;
  TEST_ASSERT_FALSE(f.timedOut(999999));
}

// The timeout still works when millis wraps past 0xFFFFFFFF.
void test_timeout_across_wrap() {
  InFlight f;
  f.start(7, 0xFFFFFFFFu - 10);
  TEST_ASSERT_FALSE(f.timedOut(kInFlightTimeoutMs - 12));  // 34999 ms later
  TEST_ASSERT_TRUE(f.timedOut(kInFlightTimeoutMs - 11));   // 35000 ms later
  TEST_ASSERT_FALSE(f.busy());
}

// Runs every test.
int main() {
  UNITY_BEGIN();
  RUN_TEST(test_start_makes_busy);
  RUN_TEST(test_wrong_id_ack_ignored);
  RUN_TEST(test_right_id_ack_frees);
  RUN_TEST(test_dropped_frees);
  RUN_TEST(test_timeout_edge);
  RUN_TEST(test_free_slot_never_times_out);
  RUN_TEST(test_timeout_across_wrap);
  return UNITY_END();
}
