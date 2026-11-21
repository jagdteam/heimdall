// Host-side tests for SHA-256 against the NIST FIPS 180-4 example values (run with: pio test -e native).
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unity.h>

#include "sha256.h"

// Unity calls these around every test; nothing to set up.
void setUp() {}
void tearDown() {}

// Writes the 32-byte digest as 64 lowercase hex chars plus a NUL.
static void toHex(const uint8_t digest[32], char out[65]) {
  for (int i = 0; i < 32; ++i) snprintf(out + 2 * i, 3, "%02x", digest[i]);
}

// Hashes a C string in one call and returns its hex digest in `hex`.
static void hashText(const char* text, char hex[65]) {
  uint8_t digest[32];
  sha256(reinterpret_cast<const uint8_t*>(text), strlen(text), digest);
  toHex(digest, hex);
}

// The empty message (FIPS 180-4 example, also in NIST's SHAVS short messages).
void test_empty() {
  char hex[65];
  hashText("", hex);
  TEST_ASSERT_EQUAL_STRING("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", hex);
}

// "abc", the one-block example in FIPS 180-4.
void test_abc() {
  char hex[65];
  hashText("abc", hex);
  TEST_ASSERT_EQUAL_STRING("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", hex);
}

// The 448-bit two-block example in FIPS 180-4: its padding does not fit in the first block.
void test_two_blocks() {
  char hex[65];
  hashText("abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq", hex);
  TEST_ASSERT_EQUAL_STRING("248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1", hex);
}

// One million 'a's fed 1000 at a time, the long example in FIPS 180-4.
void test_million_a() {
  uint8_t chunk[1000];
  memset(chunk, 'a', sizeof(chunk));
  Sha256 h;
  for (int i = 0; i < 1000; ++i) h.update(chunk, sizeof(chunk));
  uint8_t digest[32];
  h.finish(digest);
  char hex[65];
  toHex(digest, hex);
  TEST_ASSERT_EQUAL_STRING("cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0", hex);
}

// Feeding a message in odd-sized pieces gives the same digest as one call, for every length around the
// 55, 56 and 64 byte block edges where the padding changes.
void test_pieces_match_one_call() {
  uint8_t msg[200];
  for (int i = 0; i < 200; ++i) msg[i] = static_cast<uint8_t>(i * 7 + 3);
  for (size_t len = 0; len <= 200; ++len) {
    uint8_t whole[32];
    sha256(msg, len, whole);
    Sha256 h;
    size_t at = 0;
    for (size_t piece = 1; at < len; piece = piece % 13 + 1) {
      size_t n = len - at < piece ? len - at : piece;
      h.update(msg + at, n);
      at += n;
    }
    uint8_t pieces[32];
    h.finish(pieces);
    TEST_ASSERT_EQUAL_UINT8_ARRAY(whole, pieces, 32);
  }
}

// Runs every test.
int main() {
  UNITY_BEGIN();
  RUN_TEST(test_empty);
  RUN_TEST(test_abc);
  RUN_TEST(test_two_blocks);
  RUN_TEST(test_million_a);
  RUN_TEST(test_pieces_match_one_call);
  return UNITY_END();
}
