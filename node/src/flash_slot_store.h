// The reading queue's flash store: the default partition table's unused `spiffs` data partition, used raw.
#ifndef FLASH_SLOT_STORE_H
#define FLASH_SLOT_STORE_H

#include <esp_partition.h>
#include <slot_store.h>

class FlashSlotStore : public SlotStore {
 public:
  // Finds the partition and works out how many slots fit. Returns false (and prints an ERROR) when the
  // partition is missing or holds less than one sector. Prints the slot count once on success.
  bool begin();

  uint32_t slotCount() const override { return slotCount_; }
  bool read(uint32_t slot, uint8_t* buf) override;
  bool write(uint32_t slot, const uint8_t* buf) override;
  bool markSent(uint32_t slot) override;
  bool eraseSector(uint32_t sector) override;

  // The slot the last successful write() went to, for the QUEUED line.
  uint32_t lastWrittenSlot() const { return lastWritten_; }

 private:
  const esp_partition_t* part_ = nullptr;
  uint32_t slotCount_ = 0;
  uint32_t lastWritten_ = 0;

  // Byte offset of a slot inside the partition: slots never straddle a sector.
  static size_t offsetOf(uint32_t slot) {
    return (slot / kSlotsPerSector) * kSectorSize + (slot % kSlotsPerSector) * kSlotSize;
  }
};

#endif
