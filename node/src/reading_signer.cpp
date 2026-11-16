// Signs each reading body inside the ATECC608A: SHA-256 of the signing input on the ESP32, then
// the chip's Sign command on that digest with slot 0's key.
#include "reading_signer.h"

#include <Arduino.h>
#include <mbedtls/sha256.h>
#include <string.h>

#include "atecc_hal.h"

static const uint16_t kKeySlot = 0;  // node-01's signing key (node/README.md, slot layout)

static ATCAIfaceCfg chipConfig;  // atcab_init keeps a pointer to it, so it must outlive begin()

bool ReadingSigner::begin() {
  ateccHalConfig(&chipConfig);
  ATCA_STATUS status = atcab_init(&chipConfig);
  if (status == ATCA_SUCCESS) {
    // atcab_init only sets the library up and never talks to the chip, so read its serial number
    // to find out at boot whether it answers.
    uint8_t serial[9];
    status = atcab_read_serial_number(serial);
  }
  if (status != ATCA_SUCCESS) {
    Serial.printf("ERROR: ATECC608A not answering at 0x60 (status %d); readings will not be sent\n",
                  (int)status);
    return false;
  }
  ready_ = true;
  return true;
}

const char* ReadingSigner::sign(const char* body, uint32_t seq) {
  if (!ready_) {
    Serial.printf("ERROR: reading seq=%lu not sent: the ATECC608A did not start\n",
                  (unsigned long)seq);
    return nullptr;
  }
  size_t inputLen = jwsSigningInput(body, strlen(body), input_, sizeof(input_));
  uint8_t digest[32];
  // is224 = 0 selects SHA-256.
  if (inputLen == 0 || mbedtls_sha256_ret((const unsigned char*)input_, inputLen, digest, 0) != 0) {
    Serial.printf("ERROR: reading seq=%lu not sent: could not hash the signing input\n",
                  (unsigned long)seq);
    return nullptr;
  }
  uint8_t signature[64];  // r || s, 32 bytes each, as the JWS needs
  uint32_t start = millis();
  ATCA_STATUS status = atcab_sign(kKeySlot, digest, signature);
  lastSignMs_ = millis() - start;
  if (status != ATCA_SUCCESS) {
    Serial.printf("ERROR: reading seq=%lu not sent: the ATECC608A refused to sign (status %d)\n",
                  (unsigned long)seq, (int)status);
    return nullptr;
  }
  if (jwsCompact(input_, inputLen, signature, message_, sizeof(message_)) == 0) {
    Serial.printf("ERROR: reading seq=%lu not sent: the signed message did not fit\n",
                  (unsigned long)seq);
    return nullptr;
  }
  return message_;
}

uint32_t ReadingSigner::lastSignMs() const { return lastSignMs_; }
