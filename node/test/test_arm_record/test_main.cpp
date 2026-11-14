// Host-side tests for the arm record encoding (run with: pio test -e native).
#include <stdint.h>
#include <unity.h>

#include "arm_record.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// A record encoded and decoded again comes back the same.
void test_round_trip() {
  ArmRecord in;
  in.armed = true;
  in.tamper = true;
  in.refX = 0.25f;
  in.refY = -1.5f;
  in.refZ = 9.81f;
  uint8_t bytes[kArmRecordBytes];
  encodeArmRecord(in, bytes);
  ArmRecord out;
  TEST_ASSERT_TRUE(decodeArmRecord(bytes, kArmRecordBytes, out));
  TEST_ASSERT_TRUE(out.armed);
  TEST_ASSERT_TRUE(out.tamper);
  TEST_ASSERT_EQUAL_FLOAT(0.25f, out.refX);
  TEST_ASSERT_EQUAL_FLOAT(-1.5f, out.refY);
  TEST_ASSERT_EQUAL_FLOAT(9.81f, out.refZ);
}

// The layout is fixed: version 1, then the two flags, then the three floats.
void test_layout() {
  ArmRecord in;
  in.armed = true;
  uint8_t bytes[kArmRecordBytes];
  encodeArmRecord(in, bytes);
  TEST_ASSERT_EQUAL(15, kArmRecordBytes);
  TEST_ASSERT_EQUAL_UINT8(1, bytes[0]);
  TEST_ASSERT_EQUAL_UINT8(1, bytes[1]);
  TEST_ASSERT_EQUAL_UINT8(0, bytes[2]);
}

// A block of the wrong length is rejected and the output is left alone.
void test_wrong_length_rejected() {
  uint8_t bytes[kArmRecordBytes];
  encodeArmRecord(ArmRecord(), bytes);
  ArmRecord out;
  out.refX = 7.0f;
  TEST_ASSERT_FALSE(decodeArmRecord(bytes, kArmRecordBytes - 1, out));
  TEST_ASSERT_FALSE(decodeArmRecord(bytes, kArmRecordBytes + 1, out));
  TEST_ASSERT_EQUAL_FLOAT(7.0f, out.refX);
}

// A version other than 1 is rejected.
void test_wrong_version_rejected() {
  uint8_t bytes[kArmRecordBytes];
  encodeArmRecord(ArmRecord(), bytes);
  bytes[0] = 2;
  ArmRecord out;
  TEST_ASSERT_FALSE(decodeArmRecord(bytes, kArmRecordBytes, out));
}

// A flag byte other than 0 or 1 is rejected, for either flag.
void test_bad_flag_rejected() {
  uint8_t bytes[kArmRecordBytes];
  encodeArmRecord(ArmRecord(), bytes);
  bytes[1] = 2;
  ArmRecord out;
  TEST_ASSERT_FALSE(decodeArmRecord(bytes, kArmRecordBytes, out));
  bytes[1] = 0;
  bytes[2] = 2;
  TEST_ASSERT_FALSE(decodeArmRecord(bytes, kArmRecordBytes, out));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_round_trip);
  RUN_TEST(test_layout);
  RUN_TEST(test_wrong_length_rejected);
  RUN_TEST(test_wrong_version_rejected);
  RUN_TEST(test_bad_flag_rejected);
  return UNITY_END();
}
