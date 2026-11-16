// node-01's chip facts and the read-only checks the provisioning commands share: the reviewed
// config layout, reading and decoding the chip, and verifying a signature on the ESP32.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace provision {

const char kSerial[] = "0123F856F1AE3933EE";  // node-01's chip, read 2026-11-12 and 2026-11-13
const uint16_t kKeySlot = 0;


// CRC-16 (atCRC) of the 128 reviewed bytes as they are before the config lock. The chip refuses the
// lock unless its own config gives this exact value.
const uint16_t kReviewedCrc = 0x486A;

const uint8_t kLockValue = 86;   // data zone lock: 0x55 open, 0x00 locked
const uint8_t kLockConfig = 87;  // config zone lock: 0x55 open, 0x00 locked
const uint8_t kSlotLocked = 88;  // bit n = 0 means slot n is locked for good
const uint8_t kOpen = 0x55;
const uint8_t kLocked = 0x00;

// What one read of the chip says: the config bytes and the three locks decoded from them.
struct Chip {
  uint8_t config[128];
  bool configLocked;
  bool dataLocked;
  bool slot0Locked;
};

void printHex(const uint8_t* data, size_t len);
bool readChip(Chip* chip);
bool matchesReviewed(const Chip& chip);
uint16_t configCrc(const uint8_t config[128]);
bool serialMatches();
void printPublicKey(const uint8_t xy[64]);
bool verifiesOnEsp32(const uint8_t xy[64], const uint8_t digest[32], const uint8_t signature[64]);

}  // namespace provision
