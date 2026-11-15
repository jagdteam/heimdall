// Host-side tests for packReadingBody (run with: pio test -e native).
#include <math.h>
#include <stdint.h>
#include <string.h>
#include <unity.h>

#include "reading_body.h"

// The example body from docs/data-schema.md, 155 bytes.
static const char kExample[] =
    R"JSON({"v":1,"node":"node-01","boot":3,"seq":51204,"ts":1794212345678,"up_ms":9015000,"p_hpa":1009.842,"temp_c":21.63,"tilt_deg":0.2,"armed":true,"tamper":false})JSON";

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// Builds the schema example reading; tests change one field at a time.
static ReadingFields exampleFields() {
  ReadingFields f;
  f.node = "node-01";
  f.boot = 3;
  f.seq = 51204;
  f.tsMs = 1794212345678ULL;
  f.upMs = 9015000ULL;
  f.pHpa = 1009.842;
  f.tempC = 21.63;
  f.tiltDeg = 0.2;
  f.armed = true;
  f.tamper = false;
  return f;
}

// The schema example packs byte for byte and returns its length.
void test_schema_example() {
  char out[kReadingBodyMax];
  size_t n = packReadingBody(exampleFields(), out, sizeof(out));
  TEST_ASSERT_EQUAL_UINT(155, n);
  TEST_ASSERT_EQUAL_UINT(strlen(kExample), n);
  TEST_ASSERT_EQUAL_STRING(kExample, out);
}

// A NAN tilt (not armed) prints null.
void test_nan_tilt_prints_null() {
  ReadingFields f = exampleFields();
  f.tiltDeg = NAN;
  char out[kReadingBodyMax];
  TEST_ASSERT_TRUE(packReadingBody(f, out, sizeof(out)) > 0);
  TEST_ASSERT_NOT_NULL(strstr(out, "\"tilt_deg\":null,"));
}

// The flags print as false and true as given.
void test_flags_print() {
  ReadingFields f = exampleFields();
  f.armed = false;
  f.tamper = true;
  char out[kReadingBodyMax];
  TEST_ASSERT_TRUE(packReadingBody(f, out, sizeof(out)) > 0);
  TEST_ASSERT_NOT_NULL(strstr(out, "\"armed\":false,\"tamper\":true}"));
}

// Node ids outside [a-z0-9-]{1,32} are refused.
void test_bad_node_ids_rejected() {
  const char* bad[] = {"", "Node-01", "node_01", "123456789012345678901234567890123"};
  char out[kReadingBodyMax];
  for (size_t i = 0; i < sizeof(bad) / sizeof(bad[0]); i++) {
    ReadingFields f = exampleFields();
    f.node = bad[i];
    TEST_ASSERT_EQUAL_UINT(0, packReadingBody(f, out, sizeof(out)));
  }
}

// A 32 character id is the longest that is accepted.
void test_longest_node_id_accepted() {
  ReadingFields f = exampleFields();
  f.node = "12345678901234567890123456789012";
  char out[kReadingBodyMax];
  TEST_ASSERT_TRUE(packReadingBody(f, out, sizeof(out)) > 0);
}

// NAN or infinite pressure or temperature is refused, not sent as a wrong body.
void test_non_finite_values_rejected() {
  char out[kReadingBodyMax];
  ReadingFields f = exampleFields();
  f.pHpa = NAN;
  TEST_ASSERT_EQUAL_UINT(0, packReadingBody(f, out, sizeof(out)));
  f = exampleFields();
  f.tempC = NAN;
  TEST_ASSERT_EQUAL_UINT(0, packReadingBody(f, out, sizeof(out)));
  f = exampleFields();
  f.pHpa = INFINITY;
  TEST_ASSERT_EQUAL_UINT(0, packReadingBody(f, out, sizeof(out)));
  f = exampleFields();
  f.tempC = -INFINITY;
  TEST_ASSERT_EQUAL_UINT(0, packReadingBody(f, out, sizeof(out)));
  f = exampleFields();
  f.tiltDeg = INFINITY;
  TEST_ASSERT_EQUAL_UINT(0, packReadingBody(f, out, sizeof(out)));
}

// A buffer one byte too small is refused and left as an empty string.
void test_buffer_one_too_small() {
  char out[155];
  memset(out, 'x', sizeof(out));
  TEST_ASSERT_EQUAL_UINT(0, packReadingBody(exampleFields(), out, 155));
  TEST_ASSERT_EQUAL_STRING("", out);
}

// A buffer of exactly length + 1 is enough.
void test_buffer_exact_fit() {
  char out[156];
  TEST_ASSERT_EQUAL_UINT(155, packReadingBody(exampleFields(), out, 156));
  TEST_ASSERT_EQUAL_STRING(kExample, out);
}

// A zero size buffer is refused without writing.
void test_zero_size_buffer() {
  char out[1] = {'x'};
  TEST_ASSERT_EQUAL_UINT(0, packReadingBody(exampleFields(), out, 0));
  TEST_ASSERT_EQUAL_CHAR('x', out[0]);
}

// A value that rounds to negative zero prints as positive zero.
void test_negative_zero_prints_positive() {
  ReadingFields f = exampleFields();
  f.tempC = -0.001;
  f.pHpa = -0.0001;
  f.tiltDeg = -0.01;
  char out[kReadingBodyMax];
  TEST_ASSERT_TRUE(packReadingBody(f, out, sizeof(out)) > 0);
  TEST_ASSERT_NOT_NULL(strstr(out, "\"p_hpa\":0.000,"));
  TEST_ASSERT_NOT_NULL(strstr(out, "\"temp_c\":0.00,"));
  TEST_ASSERT_NOT_NULL(strstr(out, "\"tilt_deg\":0.0,"));
}

// A real negative temperature keeps its minus sign.
void test_negative_temperature_keeps_sign() {
  ReadingFields f = exampleFields();
  f.tempC = -3.456;
  char out[kReadingBodyMax];
  TEST_ASSERT_TRUE(packReadingBody(f, out, sizeof(out)) > 0);
  TEST_ASSERT_NOT_NULL(strstr(out, "\"temp_c\":-3.46,"));
}

// The largest counters and big 64-bit times pack in full and fit kReadingBodyMax.
void test_max_values() {
  ReadingFields f = exampleFields();
  f.boot = 4294967295u;
  f.seq = 4294967295u;
  f.tsMs = 18446744073709551615ULL;
  f.upMs = 9007199254740993ULL;
  char out[kReadingBodyMax];
  TEST_ASSERT_TRUE(packReadingBody(f, out, sizeof(out)) > 0);
  TEST_ASSERT_NOT_NULL(strstr(out, "\"boot\":4294967295,\"seq\":4294967295,"));
  TEST_ASSERT_NOT_NULL(strstr(out, "\"ts\":18446744073709551615,"));
  TEST_ASSERT_NOT_NULL(strstr(out, "\"up_ms\":9007199254740993,"));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_schema_example);
  RUN_TEST(test_nan_tilt_prints_null);
  RUN_TEST(test_flags_print);
  RUN_TEST(test_bad_node_ids_rejected);
  RUN_TEST(test_longest_node_id_accepted);
  RUN_TEST(test_non_finite_values_rejected);
  RUN_TEST(test_buffer_one_too_small);
  RUN_TEST(test_buffer_exact_fit);
  RUN_TEST(test_zero_size_buffer);
  RUN_TEST(test_negative_zero_prints_positive);
  RUN_TEST(test_negative_temperature_keeps_sign);
  RUN_TEST(test_max_values);
  return UNITY_END();
}
