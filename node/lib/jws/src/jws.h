// Assembles ES256 JWS compact messages (docs/data-schema.md, "Signing"); no hashing or signing happens here.
#ifndef JWS_H
#define JWS_H

#include <stddef.h>
#include <stdint.h>

// The fixed header, the base64url of {"alg":"ES256"}.
const char kJwsHeader[] = "eyJhbGciOiJFUzI1NiJ9";

// A buffer size that always fits a message: a 155-byte body makes a 315-byte message per the schema.
const size_t kJwsMax = 512;

// Writes header + "." + base64url(body) into `out` plus a NUL and returns the length without the NUL.
// These exact bytes are what the device hashes with SHA-256 and signs. Returns 0 when it does not fit.
size_t jwsSigningInput(const char* body, size_t bodyLen, char* out, size_t outSize);

// Writes signingInput + "." + base64url(r || s) into `out` plus a NUL and returns the length without the NUL.
// Returns 0 when it does not fit. `out` must not overlap signingInput.
size_t jwsCompact(const char* signingInput, size_t inputLen, const uint8_t signature[64], char* out, size_t outSize);

#endif
