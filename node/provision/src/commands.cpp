// See commands.h.
#include "commands.h"

#include <Arduino.h>
#include <string.h>

#include "atecc_hal.h"
#include "chip.h"
#include "jws.h"
#include "mbedtls/sha256.h"

namespace provision {

namespace {

const char kTestBody[] = "{\"test\":\"hmdl-29 provisioning\",\"chip\":\"0123F856F1AE3933EE\"}";

// The last SIGN TEST in this boot, and the public key it used. LOCK DATA needs one for the current key.
enum class SignResult { None, Verified, ChipRefused, Bad };
SignResult signResult = SignResult::None;
uint8_t signKey[64] = {0};

}  // namespace

// STATUS: prints the chip's serial, locks, layout check and CRC, then the next command to type.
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

// LOCK CONFIG: locks the config zone for good, only if the bytes and their CRC are the reviewed ones.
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

// GENKEY: makes a new key pair in slot 0 inside the chip, reads the public key back, and prints it.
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

// PUBKEY: prints slot 0's public key again, for example to rebuild keys/node-01.pub.
void pubKey() {
  if (!serialMatches()) return;
  uint8_t xy[64];
  ATCA_STATUS status = atcab_get_pubkey(kKeySlot, xy);
  Serial.printf("PUBKEY: status %d\n", (int)status);
  if (status == ATCA_SUCCESS) printPublicKey(xy);
}

// SIGN TEST: signs a test body with slot 0, verifies it on the ESP32 with mbedtls, and prints the
// JWS for verify.py. The result is kept, because LOCK DATA needs a good test of the current key.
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
  if (status != ATCA_SUCCESS && status != ATCA_EXECUTION_ERROR) {
    signResult = SignResult::Bad;  // could not reach the chip: no answer about the key at all
    Serial.println("SIGN TEST: FAILED, the chip did not answer. Do not lock the data zone.");
    return;
  }
  if (status == ATCA_EXECUTION_ERROR) {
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

// LOCK DATA: locks the data zone for good, only after a SIGN TEST of the current key in this boot
// and with the first 8 hex digits of that key typed in, so the locked key is the tested one.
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

// Runs one typed line. The permanent commands only match with node-01's serial number in them.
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

}  // namespace provision
