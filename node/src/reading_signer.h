// Signs each reading body inside the ATECC608A and packs it as an ES256 JWS compact message
// (docs/data-schema.md, "Signing"; ADR 0004). The private key never leaves the chip's slot 0.
#ifndef READING_SIGNER_H
#define READING_SIGNER_H

#include <jws.h>
#include <stdint.h>

class ReadingSigner {
 public:
  // Opens the chip over I2C (Wire.begin must already have run). Prints an ERROR and returns false
  // when the chip does not answer; sign() then refuses every reading, so nothing goes out unsigned.
  bool begin();

  // Signs body (reading seq, for the error line) and writes the raw signature r || s into `signature`.
  // Returns false after printing why. Blocks the loop for the chip's signing time. The reading queue
  // stores the body and signature and rebuilds the JWS when it sends.
  bool sign(const char* body, uint32_t seq, uint8_t signature[64]);

  // How long the last chip Sign took, in ms.
  uint32_t lastSignMs() const;

 private:
  bool ready_ = false;
  uint32_t lastSignMs_ = 0;
  char input_[kJwsMax] = {};
};

#endif
