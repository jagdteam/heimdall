// Base64url (RFC 4648 section 5) without padding, free of Arduino code so it is tested on the host.
#ifndef BASE64URL_H
#define BASE64URL_H

#include <stddef.h>
#include <stdint.h>

// Writes the unpadded base64url of `in` into `out` plus a NUL and returns the length without the NUL.
// Returns 0 when the text plus NUL does not fit outSize (an empty input also gives 0, with `out` an empty string).
size_t base64urlEncode(const uint8_t* in, size_t len, char* out, size_t outSize);

// Decodes `len` chars of unpadded base64url into `out` and stores the byte count in *outLen.
// Returns false (and sets *outLen to 0) on '=', '+', '/', any char outside the alphabet, a length of 1 mod 4,
// non-zero leftover bits in the last char, or a result larger than outSize.
bool base64urlDecode(const char* in, size_t len, uint8_t* out, size_t outSize, size_t* outLen);

#endif
