// SHA-256 as NIST FIPS 180-4 sections 4.1.2, 4.2.2, 5.1.1, 5.3.3 and 6.2 describe it (see sha256.h).
#include "sha256.h"

#include <string.h>

// The 64 round constants K (FIPS 180-4 section 4.2.2): the first 32 bits of the fractional parts of the
// cube roots of the first 64 primes.
static const uint32_t kRound[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};

// Rotates x right by n bits (ROTR in FIPS 180-4 section 3.2).
static uint32_t rotr(uint32_t x, int n) { return (x >> n) | (x << (32 - n)); }

// Reads 4 bytes as a big-endian word.
static uint32_t loadBe(const uint8_t* p) {
  return (uint32_t(p[0]) << 24) | (uint32_t(p[1]) << 16) | (uint32_t(p[2]) << 8) | uint32_t(p[3]);
}

// Starts from the initial hash value H(0) (FIPS 180-4 section 5.3.3).
Sha256::Sha256()
    : state_{0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19},
      block_{} {}

// One block: expand it to the 64-word schedule W, run the 64 rounds, then add into the state (section 6.2.2).
void Sha256::compress(const uint8_t block[64]) {
  uint32_t w[64];
  for (int t = 0; t < 16; ++t) w[t] = loadBe(block + 4 * t);
  for (int t = 16; t < 64; ++t) {
    uint32_t s0 = rotr(w[t - 15], 7) ^ rotr(w[t - 15], 18) ^ (w[t - 15] >> 3);
    uint32_t s1 = rotr(w[t - 2], 17) ^ rotr(w[t - 2], 19) ^ (w[t - 2] >> 10);
    w[t] = w[t - 16] + s0 + w[t - 7] + s1;
  }
  uint32_t v[8];
  memcpy(v, state_, sizeof(v));  // a, b, c, d, e, f, g, h
  for (int t = 0; t < 64; ++t) {
    uint32_t big1 = rotr(v[4], 6) ^ rotr(v[4], 11) ^ rotr(v[4], 25);
    uint32_t ch = (v[4] & v[5]) ^ (~v[4] & v[6]);
    uint32_t t1 = v[7] + big1 + ch + kRound[t] + w[t];
    uint32_t big0 = rotr(v[0], 2) ^ rotr(v[0], 13) ^ rotr(v[0], 22);
    uint32_t maj = (v[0] & v[1]) ^ (v[0] & v[2]) ^ (v[1] & v[2]);
    memmove(v + 1, v, 7 * sizeof(uint32_t));  // h = g, g = f, ..., b = a
    v[4] += t1;                               // e = d + T1
    v[0] = t1 + big0 + maj;                   // a = T1 + T2
  }
  for (int i = 0; i < 8; ++i) state_[i] += v[i];
}

// Fills the block buffer and compresses each block as it fills.
void Sha256::update(const uint8_t* data, size_t len) {
  totalBytes_ += len;
  while (len > 0) {
    size_t n = 64 - used_ < len ? 64 - used_ : len;
    memcpy(block_ + used_, data, n);
    used_ += n;
    data += n;
    len -= n;
    if (used_ == 64) {
      compress(block_);
      used_ = 0;
    }
  }
}

// Pads with 0x80, zeros, then the bit length as 64 bits big-endian (section 5.1.1), and writes H big-endian.
void Sha256::finish(uint8_t digest[32]) {
  uint64_t bits = totalBytes_ * 8;
  block_[used_++] = 0x80;
  if (used_ > 56) {  // no room for the length in this block: finish it and pad a new one
    memset(block_ + used_, 0, 64 - used_);
    compress(block_);
    used_ = 0;
  }
  memset(block_ + used_, 0, 56 - used_);
  for (int i = 0; i < 8; ++i) block_[56 + i] = uint8_t(bits >> (56 - 8 * i));
  compress(block_);
  used_ = 0;
  for (int i = 0; i < 8; ++i) {
    for (int j = 0; j < 4; ++j) digest[4 * i + j] = uint8_t(state_[i] >> (24 - 8 * j));
  }
}

// Hashes `len` bytes in one call.
void sha256(const uint8_t* data, size_t len, uint8_t digest[32]) {
  Sha256 h;
  h.update(data, len);
  h.finish(digest);
}
