// Base64url encode and decode without padding (see base64url.h).
#include "base64url.h"

// The 64 symbols of the URL-safe alphabet: '-' and '_' replace '+' and '/'.
static const char kAlphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";

// Returns the 6-bit value of one alphabet char, or -1 for any other char (including '=', '+' and '/').
static int symbolValue(char c) {
  if (c >= 'A' && c <= 'Z') return c - 'A';
  if (c >= 'a' && c <= 'z') return c - 'a' + 26;
  if (c >= '0' && c <= '9') return c - '0' + 52;
  if (c == '-') return 62;
  if (c == '_') return 63;
  return -1;
}

// Encodes `in` to unpadded base64url; each 3 bytes become 4 chars, a 1 or 2 byte tail becomes 2 or 3 chars.
size_t base64urlEncode(const uint8_t* in, size_t len, char* out, size_t outSize) {
  size_t chars = (len / 3) * 4 + (len % 3 == 0 ? 0 : len % 3 + 1);
  if (chars + 1 > outSize) return 0;
  size_t o = 0;
  for (size_t i = 0; i < len; i += 3) {
    uint32_t group = (uint32_t)in[i] << 16;
    if (i + 1 < len) group |= (uint32_t)in[i + 1] << 8;
    if (i + 2 < len) group |= in[i + 2];
    out[o++] = kAlphabet[(group >> 18) & 63];
    out[o++] = kAlphabet[(group >> 12) & 63];
    if (i + 1 < len) out[o++] = kAlphabet[(group >> 6) & 63];
    if (i + 2 < len) out[o++] = kAlphabet[group & 63];
  }
  out[o] = '\0';
  return o;
}

// Decodes unpadded base64url, rejecting anything that is not the one canonical encoding of some bytes.
bool base64urlDecode(const char* in, size_t len, uint8_t* out, size_t outSize, size_t* outLen) {
  *outLen = 0;
  if (len % 4 == 1) return false;
  size_t bytes = (len / 4) * 3 + (len % 4 == 0 ? 0 : len % 4 - 1);
  if (bytes > outSize) return false;
  uint32_t acc = 0;  // bits not yet written out
  int bits = 0;      // how many bits acc holds
  size_t o = 0;
  for (size_t i = 0; i < len; i++) {
    int v = symbolValue(in[i]);
    if (v < 0) return false;
    acc = (acc << 6) | (uint32_t)v;
    bits += 6;
    if (bits >= 8) {
      bits -= 8;
      out[o++] = (uint8_t)(acc >> bits);
      acc &= (1u << bits) - 1;
    }
  }
  if (acc != 0) return false;  // leftover bits must be zero
  *outLen = o;
  return true;
}
