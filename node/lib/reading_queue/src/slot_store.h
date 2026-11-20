// The flash slot store the reading queue sits on, and the slot geometry both the board store and the test fake share.
// Free of Arduino and ESP-IDF code so it builds on the host.
#ifndef SLOT_STORE_H
#define SLOT_STORE_H

#include <stddef.h>
#include <stdint.h>

// One flash sector is 4 KB. A slot is 341 bytes, so 12 fit and the last 4 bytes of each sector stay unused.
const size_t kSectorSize = 4096;
const size_t kSlotSize = 341;
const uint32_t kSlotsPerSector = 12;

// Slot layout: state, body length (uint16 little-endian), CRC-16, write index, signature, then the body.
const size_t kSlotHeaderSize = 9;
const size_t kSlotSigOffset = 9;
const size_t kSlotBodyOffset = 73;
const size_t kSlotBodyMax = kSlotSize - kSlotBodyOffset;  // 268

// The state byte: erased flash, written, and PUBACKed. Each step only clears bits, so no erase is needed.
const uint8_t kStateErased = 0xFF;
const uint8_t kStateWritten = 0xA5;
const uint8_t kStateSent = 0x00;

// Raw slot storage. Slot numbers run 0 .. slotCount()-1; slot s lives in sector s / kSlotsPerSector.
class SlotStore {
 public:
  virtual ~SlotStore() {}
  // Number of slots (a whole number of sectors times kSlotsPerSector).
  virtual uint32_t slotCount() const = 0;
  // Reads kSlotSize bytes of `slot` into buf. Returns false on a store error.
  virtual bool read(uint32_t slot, uint8_t* buf) = 0;
  // Writes kSlotSize bytes into `slot`. Flash can only clear bits, so the slot must be erased. False on error.
  virtual bool write(uint32_t slot, const uint8_t* buf) = 0;
  // Sets the state byte of `slot` to kStateSent without erasing. False on error.
  virtual bool markSent(uint32_t slot) = 0;
  // Sets every byte of the sector to 0xFF. False on error.
  virtual bool eraseSector(uint32_t sector) = 0;
};

#endif
