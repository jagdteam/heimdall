// One-time provisioning for node-01's ATECC608A (HMDL-29). Not part of the node firmware.
//
// Nothing permanent happens at boot. The program prints the chip's state and waits for commands typed
// at the serial monitor (115200 baud, send a newline). The two permanent commands must include the
// chip's serial number, and LOCK DATA also the start of the public key, so a stray line or a reset
// can never trigger them. Each command re-reads the chip and refuses unless the state is exactly
// what that step expects.
//
//   STATUS                       print the chip's state again
//   LOCK CONFIG <serial>         PERMANENT: lock the config zone with the reviewed CRC
//   GENKEY <serial>              make a new private key in slot 0 (replaces any key there)
//   PUBKEY                       print slot 0's public key (hex and PEM)
//   SIGN TEST                    sign a test body with slot 0, verify it on the ESP32, print the JWS
//   LOCK DATA <serial> <8 hex>   PERMANENT: lock the data zone; <8 hex> = the first 8 hex digits
//                                of the public key that GENKEY or PUBKEY printed. Refused unless a
//                                SIGN TEST with that key in this boot verified (or the chip refused
//                                to sign, which it may do before the data lock)
//
// The config bytes are never written: the reviewed layout is the chip's factory configuration
// (node/README.md, "ATECC608A slot layout"). There is no command to lock slot 0 by itself; that
// stays off until the end of the class.
#include <Arduino.h>
#include <Wire.h>
#include <string.h>

#include "atecc_hal.h"
#include "jws.h"
#include "mbedtls/ecdsa.h"
#include "mbedtls/sha256.h"
#include "pins.h"
#include "public_key_pem.h"

extern "C" {
#include "calib/calib_command.h"  // atCRC
}

namespace {

const char kSerial[] = "0123F856F1AE3933EE";  // node-01's chip, read 2026-11-12 and 2026-11-13
const uint16_t kKeySlot = 0;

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
// CRC-16 (atCRC) of the 128 reviewed bytes as they are before the config lock. The chip refuses the
// lock unless its own config gives this exact value.
const uint16_t kReviewedCrc = 0x486A;

const uint8_t kLockValue = 86;   // data zone lock: 0x55 open, 0x00 locked
const uint8_t kLockConfig = 87;  // config zone lock: 0x55 open, 0x00 locked
const uint8_t kSlotLocked = 88;  // bit n = 0 means slot n is locked for good
const uint8_t kOpen = 0x55;
const uint8_t kLocked = 0x00;

const char kTestBody[] = "{\"test\":\"hmdl-29 provisioning\",\"chip\":\"0123F856F1AE3933EE\"}";

ATCAIfaceCfg cfg;
bool ready = false;

// The last SIGN TEST in this boot, and the public key it used. LOCK DATA needs one for the current key.
enum class SignResult { None, Verified, ChipRefused, Bad };
SignResult signResult = SignResult::None;
uint8_t signKey[64] = {0};

struct Chip {
  uint8_t config[128];
  bool configLocked;
  bool dataLocked;
  bool slot0Locked;
};

void printHex(const uint8_t* data, size_t len) {
  for (size_t i = 0; i < len; i++) Serial.printf("%02X", data[i]);
}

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

uint16_t configCrc(const uint8_t config[128]) {
  uint8_t crcLe[2];
  atCRC(128, config, crcLe);
  return (uint16_t)(crcLe[0] | (crcLe[1] << 8));
}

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

void printStatus() {
  Chip chip;
  if (!serialMatches() || !readChip(&chip)) return;
  Serial.printf("CHIP: serial %s, revision %02X %02X %02X %02X\n", kSerial, chip.config[4], chip.config[5],
                chip.config[6], chip.config[7]);
  Serial.printf("CHIP: config zone %s, data zone %s, slot 0 %s\n", chip.configLocked ? "LOCKED" : "open",
                chip.dataLocked ? "LOCKED" : "open", chip.slot0Locked ? "LOCKED" : "not locked by itself");
  bool same = matchesReviewed(chip);
  Serial.printf("CHIP: config %s the reviewed layout\n", same ? "matches" : "DOES NOT match");
  if (!chip.configLocked) {
    uint16_t crc = configCrc(chip.config);
    Serial.printf("CHIP: config CRC %04X, reviewed %04X (%s)\n", crc, kReviewedCrc, crc == kReviewedCrc ? "same" : "DIFFERENT");
  }
  if (!chip.configLocked) {
    Serial.printf("NEXT: LOCK CONFIG %s   (permanent)\n", kSerial);
  } else if (!chip.dataLocked) {
    Serial.printf("NEXT: GENKEY %s, save the key, SIGN TEST, then LOCK DATA %s <8 hex>   (permanent)\n", kSerial, kSerial);
  } else {
    Serial.println("NEXT: nothing; both zones are locked. PUBKEY and SIGN TEST still work.");
  }
}

void lockConfig() {
  Chip chip;
  if (!serialMatches() || !readChip(&chip)) return;
  if (chip.configLocked) {
    Serial.println("REFUSED: the config zone is already locked");
    return;
  }
  if (!matchesReviewed(chip) || chip.config[kLockValue] != kOpen) {
    Serial.println("REFUSED: the config does not match the reviewed layout");
    return;
  }
  uint16_t crc = configCrc(chip.config);
  if (crc != kReviewedCrc) {
    Serial.printf("REFUSED: config CRC %04X is not the reviewed %04X\n", crc, kReviewedCrc);
    return;
  }
  Serial.println("LOCKING the config zone...");
  ATCA_STATUS status = atcab_lock_config_zone_crc(kReviewedCrc);
  Serial.printf("LOCK CONFIG: status %d\n", (int)status);
  if (readChip(&chip)) {
    Serial.printf("LOCK CONFIG: config zone is %s\n", chip.configLocked ? "LOCKED" : "still open");
  }
}

void genKey() {
  Chip chip;
  if (!serialMatches() || !readChip(&chip)) return;
  // Allowed after the data lock too: slot 0 keeps GenKey until it is locked by itself, so a key that
  // never verifies can be replaced. A new key makes keys/node-01.pub stale.
  if (!chip.configLocked || chip.slot0Locked) {
    Serial.println("REFUSED: GENKEY needs the config zone locked and slot 0 not locked by itself");
    return;
  }
  if (!matchesReviewed(chip)) {
    Serial.println("REFUSED: the config does not match the reviewed layout");
    return;
  }
  uint8_t xy[64];
  signResult = SignResult::None;  // any earlier SIGN TEST was for the old key
  ATCA_STATUS status = atcab_genkey(kKeySlot, xy);
  Serial.printf("GENKEY: status %d\n", (int)status);
  if (status != ATCA_SUCCESS) {
    Serial.println("STOP: no new key. Do not lock the data zone; report this status.");
    return;
  }
  uint8_t again[64];
  status = atcab_get_pubkey(kKeySlot, again);
  if (status != ATCA_SUCCESS || memcmp(xy, again, 64) != 0) {
    Serial.printf("ERROR: reading the public key back gave status %d or a different key\n", (int)status);
    return;
  }
  printPublicKey(xy);
  if (chip.dataLocked) {
    Serial.println("WARNING: this replaced the live key. Save the new PEM over keys/node-01.pub; the old file no longer matches.");
  }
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

void pubKey() {
  if (!serialMatches()) return;
  uint8_t xy[64];
  ATCA_STATUS status = atcab_get_pubkey(kKeySlot, xy);
  Serial.printf("PUBKEY: status %d\n", (int)status);
  if (status == ATCA_SUCCESS) printPublicKey(xy);
}

void signTest() {
  if (!serialMatches()) return;
  uint8_t xy[64];
  ATCA_STATUS keyStatus = atcab_get_pubkey(kKeySlot, xy);
  if (keyStatus != ATCA_SUCCESS) {
    Serial.printf("ERROR: slot 0 gives no public key (status %d)\n", (int)keyStatus);
    return;
  }
  char input[kJwsMax];
  size_t inputLen = jwsSigningInput(kTestBody, strlen(kTestBody), input, sizeof(input));
  if (inputLen == 0) {
    Serial.println("ERROR: signing input did not fit");
    return;
  }
  uint8_t digest[32];
  if (mbedtls_sha256_ret((const unsigned char*)input, inputLen, digest, 0) != 0) {
    Serial.println("ERROR: SHA-256 failed");
    return;
  }
  uint8_t signature[64];
  uint32_t start = millis();
  ATCA_STATUS status = atcab_sign(kKeySlot, digest, signature);
  uint32_t took = millis() - start;
  Serial.printf("SIGN TEST: status %d, %lu ms\n", (int)status, (unsigned long)took);
  memcpy(signKey, xy, 64);
  if (status != ATCA_SUCCESS) {
    // The chip may refuse to sign before the data lock. LOCK DATA then still runs, and the key is
    // tested after the lock (GENKEY can replace it while slot 0 is not locked by itself).
    signResult = SignResult::ChipRefused;
    Serial.println("SIGN TEST: the chip refused to sign. If the data zone is open, LOCK DATA may still run; test again after it.");
    return;
  }
  if (!verifiesOnEsp32(xy, digest, signature)) {
    signResult = SignResult::Bad;
    Serial.println("SIGN TEST: FAILED, the signature does not verify against slot 0's public key. Do not lock the data zone.");
    return;
  }
  signResult = SignResult::Verified;
  Serial.println("SIGN TEST: verified on the ESP32 against slot 0's public key");
  char message[kJwsMax];
  if (jwsCompact(input, inputLen, signature, message, sizeof(message)) == 0) {
    Serial.println("ERROR: JWS did not fit");
    return;
  }
  Serial.print("JWS: ");
  Serial.println(message);
  Serial.println("Check it on the laptop: python node/provision/verify.py keys/node-01.pub <the JWS line>");
}

void lockData(const char* keyPrefix) {
  Chip chip;
  if (!serialMatches() || !readChip(&chip)) return;
  if (!chip.configLocked || chip.dataLocked) {
    Serial.println("REFUSED: LOCK DATA needs the config zone locked and the data zone open");
    return;
  }
  if (!matchesReviewed(chip)) {
    Serial.println("REFUSED: the config does not match the reviewed layout");
    return;
  }
  uint8_t xy[64];
  ATCA_STATUS status = atcab_get_pubkey(kKeySlot, xy);
  if (status != ATCA_SUCCESS) {
    Serial.printf("REFUSED: slot 0 gives no public key (status %d); run GENKEY first\n", (int)status);
    return;
  }
  char prefix[9];
  for (int i = 0; i < 4; i++) snprintf(prefix + 2 * i, 3, "%02X", xy[i]);
  if (strcmp(prefix, keyPrefix) != 0) {
    Serial.printf("REFUSED: slot 0's public key starts %s, not %s\n", prefix, keyPrefix);
    return;
  }
  bool sameKey = memcmp(signKey, xy, 64) == 0;
  if (!sameKey || (signResult != SignResult::Verified && signResult != SignResult::ChipRefused)) {
    Serial.println("REFUSED: run SIGN TEST with the current key first, in this boot; it must verify (or the chip must refuse to sign)");
    return;
  }
  Serial.println("LOCKING the data zone...");
  // No CRC mode: the data zone CRC covers slot 0's private key, which nobody can read.
  status = atcab_lock_data_zone();
  Serial.printf("LOCK DATA: status %d\n", (int)status);
  if (readChip(&chip)) {
    Serial.printf("LOCK DATA: data zone is %s\n", chip.dataLocked ? "LOCKED" : "still open");
  }
  uint8_t after[64];
  ATCA_STATUS afterStatus = atcab_get_pubkey(kKeySlot, after);
  Serial.printf("LOCK DATA: public key after the lock (status %d) is %s\n", (int)afterStatus,
                (afterStatus == ATCA_SUCCESS && memcmp(after, xy, 64) == 0) ? "the SAME" : "DIFFERENT");
  Serial.println("NEXT: SIGN TEST, and check it on the laptop with verify.py");
}

void handle(char* line) {
  char lockConfigCmd[64];
  char genKeyCmd[64];
  char lockDataPrefix[64];
  snprintf(lockConfigCmd, sizeof(lockConfigCmd), "LOCK CONFIG %s", kSerial);
  snprintf(genKeyCmd, sizeof(genKeyCmd), "GENKEY %s", kSerial);
  snprintf(lockDataPrefix, sizeof(lockDataPrefix), "LOCK DATA %s ", kSerial);
  size_t prefixLen = strlen(lockDataPrefix);

  if (strcmp(line, "STATUS") == 0) {
    printStatus();
  } else if (strcmp(line, lockConfigCmd) == 0) {
    lockConfig();
  } else if (strcmp(line, genKeyCmd) == 0) {
    genKey();
  } else if (strcmp(line, "PUBKEY") == 0) {
    pubKey();
  } else if (strcmp(line, "SIGN TEST") == 0) {
    signTest();
  } else if (strncmp(line, lockDataPrefix, prefixLen) == 0 && strlen(line + prefixLen) == 8) {
    lockData(line + prefixLen);
  } else {
    Serial.printf("UNKNOWN: \"%s\" (commands must match exactly, in capitals)\n", line);
  }
}

char line[96];
size_t lineLen = 0;
bool discarding = false;

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(1500);
  Serial.println();
  Serial.println("HMDL-29 ATECC608A provisioning. Lock commands are PERMANENT.");
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
  ateccHalConfig(&cfg);
  ATCA_STATUS status = atcab_init(&cfg);
  if (status != ATCA_SUCCESS) {
    Serial.printf("ERROR: atcab_init failed (status %d); nothing will run\n", (int)status);
    return;
  }
  ready = true;
  printStatus();
}

void loop() {
  if (!ready) return;
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      line[lineLen] = '\0';
      if (discarding) {
        Serial.println("UNKNOWN: line too long or not plain text, ignored");
      } else if (lineLen > 0) {
        Serial.printf("> %s\n", line);
        handle(line);
      }
      lineLen = 0;
      discarding = false;
    } else if (discarding) {
      // drop the rest of a too-long or garbled line, so no part of it can run as a command
    } else if (c < 0x20 || c > 0x7E) {
      discarding = true;  // a NUL or any non-printable byte spoils the whole line
      lineLen = 0;
    } else if (lineLen < sizeof(line) - 1) {
      line[lineLen++] = c;
    } else {
      discarding = true;
      lineLen = 0;
    }
  }
}
