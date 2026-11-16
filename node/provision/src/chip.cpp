// See chip.h.
#include "chip.h"

#include <Arduino.h>
#include <string.h>

#include "atecc_hal.h"
#include "mbedtls/ecdsa.h"
#include "public_key_pem.h"

extern "C" {
#include "calib/calib_command.h"  // atCRC
}

namespace provision {

namespace {
// The reviewed configuration: the factory bytes read 2026-11-12, node/README.md.
const uint8_t kReviewed[128] = {
    0x01, 0x23, 0xF8, 0x56, 0x00, 0x00, 0x60, 0x02, 0xF1, 0xAE, 0x39, 0x33, 0xEE, 0xC1, 0x51, 0x00,
    0xC0, 0x00, 0x00, 0x00, 0x83, 0x20, 0x87, 0x20, 0x8F, 0x20, 0xC4, 0x8F, 0x8F, 0x8F, 0x8F, 0x8F,
    0x9F, 0x8F, 0xAF, 0x8F, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0xAF, 0x8F, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0x00, 0x00, 0x00, 0xFF, 0xFF, 0xFF, 0xFF,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x55, 0x55, 0xFF, 0xFF, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x33, 0x00, 0x33, 0x00, 0x33, 0x00, 0x1C, 0x00, 0x1C, 0x00, 0x1C, 0x00, 0x1C, 0x00, 0x1C, 0x00,
    0x3C, 0x00, 0x3C, 0x00, 0x3C, 0x00, 0x3C, 0x00, 0x3C, 0x00, 0x3C, 0x00, 0x3C, 0x00, 0x1C, 0x00,
};
}  // namespace

// Prints bytes as uppercase hex with no spaces, the way the README and the key files show them.
void printHex(const uint8_t* data, size_t len) {
  for (size_t i = 0; i < len; i++) Serial.printf("%02X", data[i]);
}

// Reads the 128 config bytes and decodes the three locks. False, with an ERROR line, if the read
// fails or a lock byte is neither open nor locked, so no command acts on a state it cannot read.
bool readChip(Chip* chip) {
  ATCA_STATUS status = atcab_read_config_zone(chip->config);
  if (status != ATCA_SUCCESS) {
    Serial.printf("ERROR: reading the config zone failed (status %d)\n", (int)status);
    return false;
  }
  if ((chip->config[kLockConfig] != kOpen && chip->config[kLockConfig] != kLocked) ||
      (chip->config[kLockValue] != kOpen && chip->config[kLockValue] != kLocked)) {
    Serial.printf("ERROR: unexpected lock bytes %02X %02X\n", chip->config[kLockValue], chip->config[kLockConfig]);
    return false;
  }
  chip->configLocked = chip->config[kLockConfig] == kLocked;
  chip->dataLocked = chip->config[kLockValue] == kLocked;
  chip->slot0Locked = (chip->config[kSlotLocked] & 0x01) == 0;
  return true;
}

// True when every byte matches the reviewed layout, except the two lock bytes, which change as the
// zones are locked. Prints each differing byte.
bool matchesReviewed(const Chip& chip) {
  bool same = true;
  for (int i = 0; i < 128; i++) {
    if (i == kLockValue || i == kLockConfig) continue;
    if (chip.config[i] != kReviewed[i]) {
      Serial.printf("DIFF: byte %d is %02X, reviewed %02X\n", i, chip.config[i], kReviewed[i]);
      same = false;
    }
  }
  return same;
}

// The CRC-16 the chip checks before a config lock, over the 128 config bytes, as one number.
uint16_t configCrc(const uint8_t config[128]) {
  uint8_t crcLe[2];
  atCRC(128, config, crcLe);
  return (uint16_t)(crcLe[0] | (crcLe[1] << 8));
}

// True only on node-01's own chip, so a command meant for it can never run on another chip.
bool serialMatches() {
  uint8_t sn[9];
  ATCA_STATUS status = atcab_read_serial_number(sn);
  if (status != ATCA_SUCCESS) {
    Serial.printf("ERROR: reading the serial number failed (status %d)\n", (int)status);
    return false;
  }
  char text[19];
  for (int i = 0; i < 9; i++) snprintf(text + 2 * i, 3, "%02X", sn[i]);
  if (strcmp(text, kSerial) != 0) {
    Serial.printf("ERROR: this chip is %s, not node-01's %s\n", text, kSerial);
    return false;
  }
  return true;
}

// Prints slot 0's public key as hex and as the PEM that goes in keys/node-01.pub.
void printPublicKey(const uint8_t xy[64]) {
  Serial.print("PUBKEY: ");
  printHex(xy, 64);
  Serial.println();
  char pem[200];
  if (publicKeyPem(xy, pem, sizeof(pem)) == 0) {
    Serial.println("ERROR: PEM did not fit");
    return;
  }
  Serial.println("Save the lines below, from BEGIN to END, as keys/node-01.pub:");
  Serial.print(pem);
}

// Verifies the chip's signature on the ESP32 itself with mbedtls, independent of the chip.
bool verifiesOnEsp32(const uint8_t xy[64], const uint8_t digest[32], const uint8_t signature[64]) {
  mbedtls_ecp_group grp;
  mbedtls_ecp_point q;
  mbedtls_mpi r;
  mbedtls_mpi s;
  mbedtls_ecp_group_init(&grp);
  mbedtls_ecp_point_init(&q);
  mbedtls_mpi_init(&r);
  mbedtls_mpi_init(&s);
  uint8_t point[65];
  point[0] = 0x04;  // uncompressed X || Y
  memcpy(point + 1, xy, 64);
  bool ok = mbedtls_ecp_group_load(&grp, MBEDTLS_ECP_DP_SECP256R1) == 0 &&
            mbedtls_ecp_point_read_binary(&grp, &q, point, sizeof(point)) == 0 &&
            mbedtls_mpi_read_binary(&r, signature, 32) == 0 &&
            mbedtls_mpi_read_binary(&s, signature + 32, 32) == 0 &&
            mbedtls_ecdsa_verify(&grp, digest, 32, &q, &r, &s) == 0;
  mbedtls_mpi_free(&s);
  mbedtls_mpi_free(&r);
  mbedtls_ecp_point_free(&q);
  mbedtls_ecp_group_free(&grp);
  return ok;
}

}  // namespace provision
