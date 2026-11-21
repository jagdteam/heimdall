// Host-side tests for the full ack check: format, ES256 signature, then the fields (run with: pio test -e native).
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unity.h>

#include "ack_verify.h"
#include "vectors.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

static uint8_t schemaKey[64];
static uint8_t throwawayKey[64];

// Turns 128 hex chars into the 64 raw key bytes.
static void keyFromHex(const char* hex, uint8_t out[64]) {
  for (int i = 0; i < 64; ++i) {
    unsigned v = 0;
    sscanf(hex + 2 * i, "%2x", &v);
    out[i] = static_cast<uint8_t>(v);
  }
}

// Joins the three parts with '.' into `out`.
static void join(const char* const parts[3], char* out) {
  sprintf(out, "%s.%s.%s", parts[0], parts[1], parts[2]);
}

// The full check of a three-part message for node-01, boot 3, the given current seq.
static AckVerdict check(const char* const parts[3], const uint8_t key[64], uint32_t mySeq) {
  char msg[300];
  join(parts, msg);
  return checkAck(msg, strlen(msg), key, "node-01", 3, mySeq);
}

// The schema's signed example ack passes with the schema's example server key.
void test_schema_ack_passes() {
  TEST_ASSERT_EQUAL(AckVerdict::Ok, check(kSchemaAck, schemaKey, 51204));
  TEST_ASSERT_EQUAL(AckVerdict::Ok, check(kSchemaAck, schemaKey, 51206));
}

// The same ack fails against any other key: only the server's key can turn the green LED on.
void test_other_key_fails() {
  TEST_ASSERT_EQUAL(AckVerdict::BadSignature, check(kSchemaAck, throwawayKey, 51204));
}

// A valid ack for another node, an old boot, or a seq outside the window each fail.
void test_field_failures() {
  char msg[300];
  join(kOkAck, msg);
  size_t len = strlen(msg);
  TEST_ASSERT_EQUAL(AckVerdict::Ok, checkAck(msg, len, throwawayKey, "node-01", 3, 51204));
  TEST_ASSERT_EQUAL(AckVerdict::WrongNode, checkAck(msg, len, throwawayKey, "node-02", 3, 51204));
  TEST_ASSERT_EQUAL(AckVerdict::OldBoot, checkAck(msg, len, throwawayKey, "node-01", 4, 51204));
  TEST_ASSERT_EQUAL(AckVerdict::SeqOutOfWindow, checkAck(msg, len, throwawayKey, "node-01", 3, 51207));
  TEST_ASSERT_EQUAL(AckVerdict::SeqOutOfWindow, checkAck(msg, len, throwawayKey, "node-01", 3, 51203));
}

// A validly signed ack whose state is not ok fails, and the state is still read out for the OLED.
void test_state_not_ok() {
  TEST_ASSERT_EQUAL(AckVerdict::NotOk, check(kStaleAck, throwawayKey, 51204));
  char msg[300];
  join(kStaleAck, msg);
  ParsedAck ack;
  TEST_ASSERT_EQUAL(AckVerdict::Ok, verifyAck(msg, strlen(msg), throwawayKey, &ack));
  TEST_ASSERT_EQUAL_STRING("node-01", ack.node);
  TEST_ASSERT_EQUAL_UINT32(3, ack.boot);
  TEST_ASSERT_EQUAL_UINT32(51204, ack.seq);
  TEST_ASSERT_EQUAL_STRING("stale", ack.state);
}

// Changing any one character anywhere in the message, dots included, makes it fail.
void test_any_changed_character_fails() {
  char msg[300];
  join(kSchemaAck, msg);
  size_t len = strlen(msg);
  for (size_t i = 0; i < len; ++i) {
    char was = msg[i];
    msg[i] = (was == 'A') ? 'B' : 'A';
    if (checkAck(msg, len, schemaKey, "node-01", 3, 51204) == AckVerdict::Ok) {
      char why[64];
      snprintf(why, sizeof(why), "changed char %u still passed", static_cast<unsigned>(i));
      TEST_FAIL_MESSAGE(why);
    }
    msg[i] = was;
  }
}

// A validly signed body that is not exactly the schema's layout fails: a space, v 2, or an extra field.
void test_signed_but_wrong_layout() {
  TEST_ASSERT_EQUAL(AckVerdict::BadFormat, check(kSpacedAck, throwawayKey, 51204));
  TEST_ASSERT_EQUAL(AckVerdict::BadFormat, check(kV2Ack, throwawayKey, 51204));
  TEST_ASSERT_EQUAL(AckVerdict::BadFormat, check(kExtraAck, throwawayKey, 51204));
}

// Two parts, four parts, another header, or a short signature are rejected before any signature check.
void test_bad_shapes() {
  char msg[400];
  sprintf(msg, "%s.%s", kSchemaAck[0], kSchemaAck[1]);
  TEST_ASSERT_EQUAL(AckVerdict::BadFormat, checkAck(msg, strlen(msg), schemaKey, "node-01", 3, 51204));
  sprintf(msg, "%s.%s.%s.%s", kSchemaAck[0], kSchemaAck[1], kSchemaAck[2], kSchemaAck[2]);
  TEST_ASSERT_EQUAL(AckVerdict::BadFormat, checkAck(msg, strlen(msg), schemaKey, "node-01", 3, 51204));
  sprintf(msg, "eyJhbGciOiJub25lIn0.%s.%s", kSchemaAck[1], kSchemaAck[2]);  // {"alg":"none"}
  TEST_ASSERT_EQUAL(AckVerdict::BadFormat, checkAck(msg, strlen(msg), schemaKey, "node-01", 3, 51204));
  sprintf(msg, "%s.%s.%.84s", kSchemaAck[0], kSchemaAck[1], kSchemaAck[2]);  // 63 signature bytes
  TEST_ASSERT_EQUAL(AckVerdict::BadFormat, checkAck(msg, strlen(msg), schemaKey, "node-01", 3, 51204));
  TEST_ASSERT_EQUAL(AckVerdict::BadFormat, checkAck("", 0, schemaKey, "node-01", 3, 51204));
}

// The strict body reader takes the schema's layout and nothing near it.
void test_parse_body() {
  ParsedAck a;
  const char* good = R"({"v":1,"node":"node-01","boot":0,"seq":4294967295,"state":"rejecting"})";
  TEST_ASSERT_TRUE(parseAckBody(good, strlen(good), &a));
  TEST_ASSERT_EQUAL_UINT32(0, a.boot);
  TEST_ASSERT_EQUAL_UINT32(4294967295u, a.seq);
  TEST_ASSERT_EQUAL_STRING("rejecting", a.state);
  // 16 characters is the longest node id and state word accepted; 17 is refused.
  const char* longest = R"({"v":1,"node":"abcdefghijklmnop","boot":3,"seq":5,"state":"abcdefghijklmnop"})";
  TEST_ASSERT_TRUE(parseAckBody(longest, strlen(longest), &a));
  TEST_ASSERT_EQUAL_STRING("abcdefghijklmnop", a.node);
  TEST_ASSERT_EQUAL_STRING("abcdefghijklmnop", a.state);
  const char* bad[] = {
      R"({"v":1,"node":"abcdefghijklmnopq","boot":3,"seq":5,"state":"ok"})",  // node of 17 chars
      R"({"v":1,"node":"node-01","boot":3,"seq":5,"state":"abcdefghijklmnopq"})",  // state of 17 chars
      R"({"v":1,"node":"node-01","boot":3,"seq":4294967296,"state":"ok"})",   // seq past 32 bits
      R"({"v":1,"node":"node-01","boot":03,"seq":5,"state":"ok"})",           // leading zero
      R"({"v":1,"node":"node-01","boot":-3,"seq":5,"state":"ok"})",           // negative
      R"({"v":1,"node":"node-01","boot":3,"seq":5,"state":"ok"} )",           // trailing space
      R"({"v":1,"node":"node-01-much-too-long","boot":3,"seq":5,"state":"ok"})",  // node over 16 chars
      R"({"v":1,"node":"node\"01","boot":3,"seq":5,"state":"ok"})",           // quote inside a string
      R"({"v":1,"node":"","boot":3,"seq":5,"state":"ok"})",                   // empty node
      R"({"v":1,"node":"node-01","boot":3,"seq":5,"state":"OK"})",            // state not lowercase
      R"({"v":1,"node":"node-01","boot":3,"seq":5})",                         // no state
  };
  for (const char* b : bad) TEST_ASSERT_FALSE_MESSAGE(parseAckBody(b, strlen(b), &a), b);
}

// Loads the keys, then runs every test.
int main() {
  keyFromHex(kSchemaServerXyHex, schemaKey);
  keyFromHex(kThrowawayXyHex, throwawayKey);
  UNITY_BEGIN();
  RUN_TEST(test_schema_ack_passes);
  RUN_TEST(test_other_key_fails);
  RUN_TEST(test_field_failures);
  RUN_TEST(test_state_not_ok);
  RUN_TEST(test_any_changed_character_fails);
  RUN_TEST(test_signed_but_wrong_layout);
  RUN_TEST(test_bad_shapes);
  RUN_TEST(test_parse_body);
  return UNITY_END();
}
