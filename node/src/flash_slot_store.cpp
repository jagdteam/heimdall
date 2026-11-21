// The reading queue's flash store on the `spiffs` partition, through esp_partition_*.
#include "flash_slot_store.h"

#include <Arduino.h>

bool FlashSlotStore::begin() {
  part_ = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_SPIFFS, nullptr);
  if (part_ == nullptr) {
    Serial.println("ERROR: no spiffs partition for the reading queue; readings will not be kept");
    return false;
  }
  uint32_t sectors = part_->size / kSectorSize;
  slotCount_ = sectors * kSlotsPerSector;
  if (slotCount_ == 0) {
    Serial.println("ERROR: the spiffs partition is smaller than one sector; readings will not be kept");
    part_ = nullptr;
    return false;
  }
  Serial.printf("QUEUE: flash store has %lu sectors, %lu slots\n", (unsigned long)sectors,
                (unsigned long)slotCount_);
  return true;
}

bool FlashSlotStore::read(uint32_t slot, uint8_t* buf) {
  if (part_ == nullptr || slot >= slotCount_) return false;
  return esp_partition_read(part_, offsetOf(slot), buf, kSlotSize) == ESP_OK;
}

bool FlashSlotStore::write(uint32_t slot, const uint8_t* buf) {
  if (part_ == nullptr || slot >= slotCount_) return false;
  if (esp_partition_write(part_, offsetOf(slot), buf, kSlotSize) != ESP_OK) return false;
  lastWritten_ = slot;
  return true;
}

bool FlashSlotStore::markSent(uint32_t slot) {
  if (part_ == nullptr || slot >= slotCount_) return false;
  const uint8_t sent = kStateSent;  // clears every bit of the state byte; no erase needed
  return esp_partition_write(part_, offsetOf(slot), &sent, 1) == ESP_OK;
}

bool FlashSlotStore::eraseSector(uint32_t sector) {
  if (part_ == nullptr || sector * kSectorSize >= slotCount_ / kSlotsPerSector * kSectorSize) return false;
  return esp_partition_erase_range(part_, sector * kSectorSize, kSectorSize) == ESP_OK;
}
