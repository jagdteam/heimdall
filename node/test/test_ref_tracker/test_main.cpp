// Host-side tests for RefTracker: which ack it keeps and what the OLED's REF line says (run with: pio test -e native).
#include <string.h>
#include <unity.h>

#include "ref_tracker.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// A parsed ack for node-01 with the given boot, seq and state.
static ParsedAck ack(uint32_t boot, uint32_t seq, const char* state) {
  ParsedAck a;
  strcpy(a.node, "node-01");
  a.boot = boot;
  a.seq = seq;
  strcpy(a.state, state);
  return a;
}

// With no ack yet, REF is off and the line says NO ACK.
void test_starts_with_no_ack() {
  RefTracker t;
  TEST_ASSERT_FALSE(t.refOk("node-01", 3, 10));
  char word[kRefWordMax];
  t.refLine("node-01", 3, 10, word);
  TEST_ASSERT_EQUAL_STRING("NO ACK", word);
}

// An ok ack for this boot turns REF OK on, then off once the node's seq is 3 past it (15 s at one reading per 5 s).
void test_ok_ack_then_window_runs_out() {
  RefTracker t;
  t.keep(ack(3, 10, "ok"), 3);
  char word[kRefWordMax];
  TEST_ASSERT_TRUE(t.refOk("node-01", 3, 10));
  t.refLine("node-01", 3, 12, word);
  TEST_ASSERT_EQUAL_STRING("REF OK", word);
  TEST_ASSERT_FALSE(t.refOk("node-01", 3, 13));
  t.refLine("node-01", 3, 13, word);
  TEST_ASSERT_EQUAL_STRING("NO ACK", word);
}

// A current ack with another state shows that state in capitals, and REF stays off.
void test_other_state_is_shown() {
  RefTracker t;
  t.keep(ack(3, 10, "rejecting"), 3);
  char word[kRefWordMax];
  t.refLine("node-01", 3, 11, word);
  TEST_ASSERT_EQUAL_STRING("REJECTING", word);
  TEST_ASSERT_FALSE(t.refOk("node-01", 3, 11));
}

// An ack from an earlier boot or for another node never counts, whatever its state.
void test_old_boot_or_other_node() {
  RefTracker t;
  t.keep(ack(2, 10, "ok"), 3);
  char word[kRefWordMax];
  t.refLine("node-01", 3, 10, word);
  TEST_ASSERT_EQUAL_STRING("NO ACK", word);
  RefTracker held;
  held.keep(ack(3, 10, "ok"), 3);
  TEST_ASSERT_TRUE(held.refOk("node-01", 3, 10));
  TEST_ASSERT_FALSE(held.refOk("node-02", 3, 10));  // the same valid ack, asked about another node
}

// An older ack arriving after a newer one of the same boot is ignored, so a late ok cannot hide a newer state.
void test_older_ack_is_ignored() {
  RefTracker t;
  t.keep(ack(3, 12, "stale"), 3);
  t.keep(ack(3, 11, "ok"), 3);
  TEST_ASSERT_FALSE(t.refOk("node-01", 3, 12));
  t.keep(ack(3, 13, "ok"), 3);
  TEST_ASSERT_TRUE(t.refOk("node-01", 3, 13));
}

// A late ack from an earlier boot is not kept, so it cannot replace the current boot's ack (seen on the
// 2026-11-16 bench: an ack for boot 97 arrived while the node was on boot 99).
void test_other_boot_never_replaces() {
  RefTracker t;
  t.keep(ack(3, 12, "ok"), 3);
  t.keep(ack(2, 500, "ok"), 3);
  TEST_ASSERT_TRUE(t.refOk("node-01", 3, 12));
}

// Runs every test.
int main() {
  UNITY_BEGIN();
  RUN_TEST(test_starts_with_no_ack);
  RUN_TEST(test_ok_ack_then_window_runs_out);
  RUN_TEST(test_other_state_is_shown);
  RUN_TEST(test_old_boot_or_other_node);
  RUN_TEST(test_older_ack_is_ignored);
  RUN_TEST(test_other_boot_never_replaces);
  return UNITY_END();
}
