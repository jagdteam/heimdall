// Builds the PEM text of a P-256 public key from the chip's raw bytes (docs/data-schema.md, "Keys").
#ifndef PUBLIC_KEY_PEM_H
#define PUBLIC_KEY_PEM_H

#include <stddef.h>
#include <stdint.h>

// Writes the SubjectPublicKeyInfo PEM of the raw point X || Y (64 bytes) into `out` plus a NUL and returns the
// length without the NUL. Lines are at most 64 chars and each ends in "\n". Returns 0 when it does not fit.
size_t publicKeyPem(const uint8_t xy[64], char* out, size_t outSize);

#endif
