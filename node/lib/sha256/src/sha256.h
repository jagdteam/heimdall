// SHA-256 (NIST FIPS 180-4), free of Arduino code so the same code is tested on the host and runs on the
// node. The node hashes each ack's signing input with it before micro-ecc checks the server's signature.
#ifndef SHA256_H
#define SHA256_H

#include <stddef.h>
#include <stdint.h>

// A SHA-256 hash fed in pieces: update() any number of times, then finish() once.
class Sha256 {
 public:
  // Starts from the FIPS 180-4 initial hash value.
  Sha256();

  // Adds `len` bytes of the message.
  void update(const uint8_t* data, size_t len);

  // Pads the message, writes the 32-byte digest, and leaves the object spent (start a new one to hash again).
  void finish(uint8_t digest[32]);

 private:
  // Mixes one full 64-byte block into the state (FIPS 180-4 section 6.2.2).
  void compress(const uint8_t block[64]);

  uint32_t state_[8];
  uint8_t block_[64];
  size_t used_ = 0;         // bytes waiting in block_
  uint64_t totalBytes_ = 0;  // message length so far, for the padding
};

// Hashes `len` bytes in one call.
void sha256(const uint8_t* data, size_t len, uint8_t digest[32]);

#endif
