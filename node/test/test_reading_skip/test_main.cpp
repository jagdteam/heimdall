// Host-side tests for skipped readings (node/README.md): the fault per field, the seq a skip
// uses up, the per-boot count, and the ERROR line (run with: pio test -e native).
#include <math.h>
#include <string.h>
#include <unity.h>

#include "reading_skip.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// A value inside the BMP280's range, limits included, is no fault.
void test_value_in_range_is_no_fault() {
  TEST_ASSERT_TRUE(fieldFault(1011.5f, kBmp280MinHpa, kBmp280MaxHpa) == FieldFault::None);
  TEST_ASSERT_TRUE(fieldFault(kBmp280MinC, kBmp280MinC, kBmp280MaxC) == FieldFault::None);
  TEST_ASSERT_TRUE(fieldFault(kBmp280MaxC, kBmp280MinC, kBmp280MaxC) == FieldFault::None);
}

// NAN or infinity means the sensor gave no number at all.
void test_nan_and_infinity_are_no_value() {
  TEST_ASSERT_TRUE(fieldFault(NAN, kBmp280MinHpa, kBmp280MaxHpa) == FieldFault::NoValue);
  TEST_ASSERT_TRUE(fieldFault(INFINITY, kBmp280MinHpa, kBmp280MaxHpa) == FieldFault::NoValue);
  TEST_ASSERT_TRUE(fieldFault(-INFINITY, kBmp280MinC, kBmp280MaxC) == FieldFault::NoValue);
}

// A number outside the range, on either side, is out of range.
void test_outside_range_is_out_of_range() {
  TEST_ASSERT_TRUE(fieldFault(0.0f, kBmp280MinHpa, kBmp280MaxHpa) == FieldFault::OutOfRange);
  TEST_ASSERT_TRUE(fieldFault(180.0f, kBmp280MinC, kBmp280MaxC) == FieldFault::OutOfRange);
}

// seq starts at 0 and goes up by one per reading taken.
void test_seq_counts_from_zero() {
  ReadingSeq s;
  TEST_ASSERT_EQUAL_UINT32(0, s.take());
  TEST_ASSERT_EQUAL_UINT32(0, s.last());
  TEST_ASSERT_EQUAL_UINT32(1, s.take());
  TEST_ASSERT_EQUAL_UINT32(1, s.last());
}

// A skipped reading still uses its seq, so the next reading leaves a gap the server sees.
void test_skip_uses_up_its_seq() {
  ReadingSeq s;
  s.take();  // seq 0, sent
  s.take();  // seq 1, skipped
  s.markSkipped();
  TEST_ASSERT_EQUAL_UINT32(2, s.take());
}

// The skip count starts at 0 and counts each skip this boot.
void test_skip_count_per_boot() {
  ReadingSeq s;
  TEST_ASSERT_EQUAL_UINT32(0, s.skippedThisBoot());
  s.take();
  s.markSkipped();
  s.take();
  s.take();
  s.markSkipped();
  TEST_ASSERT_EQUAL_UINT32(2, s.skippedThisBoot());
}

// No fault: no line, and the buffer is left empty.
void test_no_line_when_both_fine() {
  char out[kSkipLineMax] = "x";
  TEST_ASSERT_EQUAL_size_t(0, formatSkipLine(4, 1011.5f, 22.0f, 0, out, sizeof(out)));
  TEST_ASSERT_EQUAL_STRING("", out);
}

// Pressure with no value from the sensor.
void test_line_for_missing_pressure() {
  char out[kSkipLineMax];
  size_t n = formatSkipLine(7, NAN, 22.5f, 1, out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING(
      "ERROR: reading seq=7 skipped: p_hpa no value from the BMP280; 1 skipped this boot", out);
  TEST_ASSERT_EQUAL_size_t(strlen(out), n);
}

// Temperature out of range, with the raw value it read and the range it should be in.
void test_line_for_temperature_out_of_range() {
  char out[kSkipLineMax];
  formatSkipLine(12, 1011.5f, 180.0f, 3, out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING(
      "ERROR: reading seq=12 skipped: temp_c out of range (read 180.00, BMP280 range -40 to 85);"
      " 3 skipped this boot",
      out);
}

// Both fields bad: one line naming both, pressure first.
void test_line_names_both_fields() {
  char out[kSkipLineMax];
  formatSkipLine(0, 0.0f, NAN, 2, out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING(
      "ERROR: reading seq=0 skipped: p_hpa out of range (read 0.00, BMP280 range 300 to 1100),"
      " temp_c no value from the BMP280; 2 skipped this boot",
      out);
}

// The largest float still fits the buffer the header gives.
void test_huge_raw_value_fits() {
  char out[kSkipLineMax];
  TEST_ASSERT_TRUE(formatSkipLine(4294967295u, 3.4e38f, -3.4e38f, 4294967295u, out, sizeof(out)) > 0);
}

// A buffer too small gives 0 and an empty string, never a cut-off line.
void test_small_buffer_gives_empty() {
  char out[20] = "x";
  TEST_ASSERT_EQUAL_size_t(0, formatSkipLine(7, NAN, 22.5f, 1, out, sizeof(out)));
  TEST_ASSERT_EQUAL_STRING("", out);
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_value_in_range_is_no_fault);
  RUN_TEST(test_nan_and_infinity_are_no_value);
  RUN_TEST(test_outside_range_is_out_of_range);
  RUN_TEST(test_seq_counts_from_zero);
  RUN_TEST(test_skip_uses_up_its_seq);
  RUN_TEST(test_skip_count_per_boot);
  RUN_TEST(test_no_line_when_both_fine);
  RUN_TEST(test_line_for_missing_pressure);
  RUN_TEST(test_line_for_temperature_out_of_range);
  RUN_TEST(test_line_names_both_fields);
  RUN_TEST(test_huge_raw_value_fits);
  RUN_TEST(test_small_buffer_gives_empty);
  return UNITY_END();
}
