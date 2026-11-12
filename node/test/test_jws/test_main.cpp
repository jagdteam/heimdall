// Host-side tests for base64url, JWS assembly and the public key PEM (run with: pio test -e native).
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unity.h>

#include "base64url.h"
#include "jws.h"
#include "public_key_pem.h"
#include "vectors.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// Joins "header.body" into `out` (the signing input the schema test vector implies).
static void joinTwo(const char* a, const char* b, char* out) {
  strcpy(out, a);
  strcat(out, ".");
  strcat(out, b);
}

// Joins "header.body.sig" into `out`.
static void joinThree(const char* a, const char* b, const char* c, char* out) {
  joinTwo(a, b, out);
  strcat(out, ".");
  strcat(out, c);
}

// Decodes a signature part into 64 bytes and checks the count.
static void decodeSig(const char* sigB64, uint8_t sig[64]) {
  size_t n = 0;
  TEST_ASSERT_TRUE(base64urlDecode(sigB64, strlen(sigB64), sig, 64, &n));
  TEST_ASSERT_EQUAL_UINT(64, n);
}

// Checks signing input and the full compact message for one signed vector.
static void checkVector(const char* body, const char* header, const char* bodyB64, const char* sigB64) {
  char want[kJwsMax];
  char out[kJwsMax];
  uint8_t sig[64];
  joinTwo(header, bodyB64, want);
  size_t n = jwsSigningInput(body, strlen(body), out, sizeof(out));
  TEST_ASSERT_EQUAL_UINT(strlen(want), n);
  TEST_ASSERT_EQUAL_STRING(want, out);
  decodeSig(sigB64, sig);
  char full[kJwsMax];
  char wantFull[kJwsMax];
  joinThree(header, bodyB64, sigB64, wantFull);
  size_t m = jwsCompact(out, n, sig, full, sizeof(full));
  TEST_ASSERT_EQUAL_UINT(strlen(wantFull), m);
  TEST_ASSERT_EQUAL_STRING(wantFull, full);
}

// The signed reading from the test vector: 315 bytes in total per the schema.
void test_reading_vector() {
  TEST_ASSERT_EQUAL_STRING(kReadingHeader, kJwsHeader);
  checkVector(kReadingBody, kReadingHeader, kReadingBodyB64, kReadingSig);
}

// The signed ack from the test vector.
void test_ack_vector() {
  static const char kAckBody[] = R"J({"v":1,"node":"node-01","boot":3,"seq":51204,"state":"ok"})J";
  checkVector(kAckBody, kAckHeader, kAckBodyB64, kAckSig);
}

// Converts the vector's raw hex X||Y into bytes.
static void hexToBytes(const char* hex, uint8_t* out, size_t n) {
  for (size_t i = 0; i < n; i++) {
    unsigned v = 0;
    sscanf(hex + 2 * i, "%2x", &v);
    out[i] = (uint8_t)v;
  }
}

// The raw key from the vector gives the node public key PEM block exactly.
void test_public_key_pem() {
  uint8_t xy[64];
  char out[256];
  TEST_ASSERT_EQUAL_UINT(128, strlen(kNodeRawHex));
  hexToBytes(kNodeRawHex, xy, 64);
  size_t n = publicKeyPem(xy, out, sizeof(out));
  TEST_ASSERT_EQUAL_UINT(strlen(kNodePem), n);
  TEST_ASSERT_EQUAL_STRING(kNodePem, out);
}

// The PEM needs its text plus a NUL; one byte less gives 0.
void test_public_key_pem_one_short() {
  uint8_t xy[64] = {0};
  char out[256];
  hexToBytes(kNodeRawHex, xy, 64);
  TEST_ASSERT_EQUAL_UINT(0, publicKeyPem(xy, out, strlen(kNodePem)));
}

// Encode then decode returns the input for lengths 0..5, and the text has no padding.
void test_round_trip_lengths() {
  const uint8_t data[5] = {0xfb, 0xff, 0x00, 0x7f, 0x80};
  for (size_t len = 0; len <= 5; len++) {
    char enc[16];
    uint8_t dec[8];
    size_t outLen = 99;
    size_t n = base64urlEncode(data, len, enc, sizeof(enc));
    TEST_ASSERT_EQUAL_UINT(strlen(enc), n);
    TEST_ASSERT_NULL(strchr(enc, '='));
    TEST_ASSERT_TRUE(base64urlDecode(enc, n, dec, sizeof(dec), &outLen));
    TEST_ASSERT_EQUAL_UINT(len, outLen);
    if (len > 0) TEST_ASSERT_EQUAL_MEMORY(data, dec, len);  // Unity rejects a zero-length compare
  }
}

// Known encodings use '-' and '_' where standard base64 uses '+' and '/'.
void test_url_alphabet() {
  const uint8_t data[2] = {0xfb, 0xff};
  char enc[8];
  TEST_ASSERT_EQUAL_UINT(3, base64urlEncode(data, 2, enc, sizeof(enc)));
  TEST_ASSERT_EQUAL_STRING("-_8", enc);
}

// Decode rejects padding, standard-alphabet chars, other chars and a length of 1 mod 4.
void test_decode_rejects_bad_input() {
  const char* bad[] = {"=", "+", "/", "a", "QQ==", "Q+", "Q/", "Q ", "QUJDR"};
  for (size_t i = 0; i < sizeof(bad) / sizeof(bad[0]); i++) {
    uint8_t out[8];
    size_t n = 5;
    TEST_ASSERT_FALSE(base64urlDecode(bad[i], strlen(bad[i]), out, sizeof(out), &n));
    TEST_ASSERT_EQUAL_UINT(0, n);
  }
}

// Non-zero leftover bits are rejected: "QR" would decode to 'A' with a stray bit set.
void test_decode_rejects_leftover_bits() {
  uint8_t out[4];
  size_t n = 0;
  TEST_ASSERT_TRUE(base64urlDecode("QQ", 2, out, sizeof(out), &n));
  TEST_ASSERT_FALSE(base64urlDecode("QR", 2, out, sizeof(out), &n));
}

// Decode fails when the result does not fit the output buffer.
void test_decode_output_too_small() {
  uint8_t out[2];
  size_t n = 0;
  TEST_ASSERT_FALSE(base64urlDecode("QUJD", 4, out, sizeof(out), &n));
}

// Encode returns 0 when the buffer is one byte short (no room for the NUL).
void test_encode_one_byte_short() {
  const uint8_t data[3] = {1, 2, 3};
  char enc[8];
  TEST_ASSERT_EQUAL_UINT(4, base64urlEncode(data, 3, enc, 5));
  TEST_ASSERT_EQUAL_UINT(0, base64urlEncode(data, 3, enc, 4));
}

// The JWS builders return 0 when the output is one byte short.
void test_jws_one_byte_short() {
  char out[kJwsMax];
  uint8_t sig[64] = {0};
  size_t n = jwsSigningInput(kReadingBody, strlen(kReadingBody), out, sizeof(out));
  TEST_ASSERT_TRUE(n > 0);
  char small[kJwsMax];
  TEST_ASSERT_EQUAL_UINT(0, jwsSigningInput(kReadingBody, strlen(kReadingBody), small, n));
  size_t m = jwsCompact(out, n, sig, small, sizeof(small));
  TEST_ASSERT_TRUE(m > 0);
  TEST_ASSERT_EQUAL_UINT(0, jwsCompact(out, n, sig, small, m));
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_reading_vector);
  RUN_TEST(test_ack_vector);
  RUN_TEST(test_public_key_pem);
  RUN_TEST(test_public_key_pem_one_short);
  RUN_TEST(test_round_trip_lengths);
  RUN_TEST(test_url_alphabet);
  RUN_TEST(test_decode_rejects_bad_input);
  RUN_TEST(test_decode_rejects_leftover_bits);
  RUN_TEST(test_decode_output_too_small);
  RUN_TEST(test_encode_one_byte_short);
  RUN_TEST(test_jws_one_byte_short);
  return UNITY_END();
}
