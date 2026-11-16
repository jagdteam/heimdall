// Host-side tests for checkAckFields (run with: pio test -e native).
#include <stdint.h>
#include <unity.h>

#include "ack_check.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// The example ack in docs/data-schema.md, checked against node-01, boot 3, seq 51204.
void test_schema_example_passes() {
  AckFields ack = {"node-01", 3, 51204, "ok"};
  TEST_ASSERT_EQUAL(AckVerdict::Ok, checkAckFields(ack, "node-01", 3, 51204));
}

// An ack for another node fails.
void test_wrong_node() {
  AckFields ack = {"node-02", 3, 51204, "ok"};
  TEST_ASSERT_EQUAL(AckVerdict::WrongNode, checkAckFields(ack, "node-01", 3, 51204));
}

// An ack for an earlier boot fails.
void test_old_boot() {
  AckFields ack = {"node-01", 2, 51204, "ok"};
  TEST_ASSERT_EQUAL(AckVerdict::OldBoot, checkAckFields(ack, "node-01", 3, 51204));
}

// A seq 2 behind passes, 3 behind fails: an ack counts for its own reading and the next two (15 s).
void test_seq_window_behind() {
  AckFields edge = {"node-01", 3, 51202, "ok"};
  TEST_ASSERT_EQUAL(AckVerdict::Ok, checkAckFields(edge, "node-01", 3, 51204));
  AckFields old = {"node-01", 3, 51201, "ok"};
  TEST_ASSERT_EQUAL(AckVerdict::SeqOutOfWindow, checkAckFields(old, "node-01", 3, 51204));
}

// A seq ahead of the node's own is out of the window.
void test_seq_ahead() {
  AckFields ack = {"node-01", 3, 51205, "ok"};
  TEST_ASSERT_EQUAL(AckVerdict::SeqOutOfWindow, checkAckFields(ack, "node-01", 3, 51204));
}

// Any state other than "ok" gives NotOk.
void test_state_not_ok() {
  AckFields stale = {"node-01", 3, 51204, "stale"};
  TEST_ASSERT_EQUAL(AckVerdict::NotOk, checkAckFields(stale, "node-01", 3, 51204));
  AckFields rejecting = {"node-01", 3, 51204, "rejecting"};
  TEST_ASSERT_EQUAL(AckVerdict::NotOk, checkAckFields(rejecting, "node-01", 3, 51204));
}

// A small mySeq must not underflow: mySeq 1 with ack seq 0 passes.
void test_small_seq_no_underflow() {
  AckFields ack = {"node-01", 3, 0, "ok"};
  TEST_ASSERT_EQUAL(AckVerdict::Ok, checkAckFields(ack, "node-01", 3, 1));
}

// The checks run in the order node, boot, seq, state.
void test_check_order() {
  AckFields ack = {"node-02", 2, 1, "stale"};
  TEST_ASSERT_EQUAL(AckVerdict::WrongNode, checkAckFields(ack, "node-01", 3, 51204));
  AckFields boot = {"node-01", 2, 1, "stale"};
  TEST_ASSERT_EQUAL(AckVerdict::OldBoot, checkAckFields(boot, "node-01", 3, 51204));
  AckFields seq = {"node-01", 3, 1, "stale"};
  TEST_ASSERT_EQUAL(AckVerdict::SeqOutOfWindow, checkAckFields(seq, "node-01", 3, 51204));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_schema_example_passes);
  RUN_TEST(test_wrong_node);
  RUN_TEST(test_old_boot);
  RUN_TEST(test_seq_window_behind);
  RUN_TEST(test_seq_ahead);
  RUN_TEST(test_state_not_ok);
  RUN_TEST(test_small_seq_no_underflow);
  RUN_TEST(test_check_order);
  return UNITY_END();
}
