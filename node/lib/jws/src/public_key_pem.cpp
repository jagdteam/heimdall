// PEM builder for a raw P-256 public key (see public_key_pem.h).
#include "public_key_pem.h"

#include <string.h>

// The fixed SubjectPublicKeyInfo DER prefix for an uncompressed P-256 point (ends in the 0x04 point marker).
static const uint8_t kDerPrefix[] = {0x30, 0x59, 0x30, 0x13, 0x06, 0x07, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x02, 0x01,
                                     0x06, 0x08, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x03, 0x01, 0x07, 0x03, 0x42, 0x00, 0x04};
static const char kBegin[] = "-----BEGIN PUBLIC KEY-----\n";
static const char kEnd[] = "-----END PUBLIC KEY-----\n";
static const char kStdAlphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
static const size_t kDerLen = sizeof(kDerPrefix) + 64;  // 91 bytes
static const size_t kLineChars = 64;

// Standard base64 with '=' padding of `in` into `out` (no NUL); returns the char count. `out` must hold 4*ceil(len/3).
static size_t base64Padded(const uint8_t* in, size_t len, char* out) {
  size_t o = 0;
  for (size_t i = 0; i < len; i += 3) {
    uint32_t group = (uint32_t)in[i] << 16;
    if (i + 1 < len) group |= (uint32_t)in[i + 1] << 8;
    if (i + 2 < len) group |= in[i + 2];
    out[o++] = kStdAlphabet[(group >> 18) & 63];
    out[o++] = kStdAlphabet[(group >> 12) & 63];
    out[o++] = i + 1 < len ? kStdAlphabet[(group >> 6) & 63] : '=';
    out[o++] = i + 2 < len ? kStdAlphabet[group & 63] : '=';
  }
  return o;
}

// Builds the PEM: header line, base64 of prefix + X || Y wrapped at 64 chars, footer line.
size_t publicKeyPem(const uint8_t xy[64], char* out, size_t outSize) {
  uint8_t der[kDerLen];
  memcpy(der, kDerPrefix, sizeof(kDerPrefix));
  memcpy(der + sizeof(kDerPrefix), xy, 64);
  char b64[128];  // 91 bytes make 124 chars
  size_t b64Len = base64Padded(der, kDerLen, b64);
  size_t lines = (b64Len + kLineChars - 1) / kLineChars;
  size_t total = (sizeof(kBegin) - 1) + b64Len + lines + (sizeof(kEnd) - 1);
  if (total + 1 > outSize) {
    if (outSize > 0) out[0] = '\0';
    return 0;
  }
  size_t o = 0;
  memcpy(out + o, kBegin, sizeof(kBegin) - 1);
  o += sizeof(kBegin) - 1;
  for (size_t i = 0; i < b64Len; i += kLineChars) {
    size_t n = b64Len - i < kLineChars ? b64Len - i : kLineChars;
    memcpy(out + o, b64 + i, n);
    o += n;
    out[o++] = '\n';
  }
  memcpy(out + o, kEnd, sizeof(kEnd) - 1);
  o += sizeof(kEnd) - 1;
  out[o] = '\0';
  return o;
}
