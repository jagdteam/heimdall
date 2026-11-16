// JWS compact assembly (see jws.h).
#include "jws.h"

#include <string.h>

#include "base64url.h"

// Appends `sep` then the base64url of `data` after the first `used` chars of `out`; returns the new length or 0.
static size_t appendPart(char* out, size_t outSize, size_t used, const uint8_t* data, size_t len) {
  if (used + 1 >= outSize) return 0;  // no room for the dot plus the NUL
  out[used] = '.';
  size_t n = base64urlEncode(data, len, out + used + 1, outSize - used - 1);
  if (n == 0 && len > 0) return 0;
  return used + 1 + n;
}

// header + "." + base64url(body).
size_t jwsSigningInput(const char* body, size_t bodyLen, char* out, size_t outSize) {
  size_t headerLen = sizeof(kJwsHeader) - 1;
  if (headerLen + 1 > outSize) return 0;
  memcpy(out, kJwsHeader, headerLen);
  size_t n = appendPart(out, outSize, headerLen, (const uint8_t*)body, bodyLen);
  if (n == 0) out[0] = '\0';
  return n;
}

// signingInput + "." + base64url(r || s); the signature is always 64 bytes.
size_t jwsCompact(const char* signingInput, size_t inputLen, const uint8_t signature[64], char* out, size_t outSize) {
  if (inputLen + 1 > outSize) return 0;
  memcpy(out, signingInput, inputLen);
  size_t n = appendPart(out, outSize, inputLen, signature, 64);
  if (n == 0) out[0] = '\0';
  return n;
}
