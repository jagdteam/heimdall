// A ring buffer of signed readings in flash, free of Arduino code so it is tested on the host.
// A reading stays until the broker's PUBACK; after a reboot recover() finds the queue again.
// The queue never prints: the caller turns the reports below into the serial WARNING lines.
#ifndef READING_QUEUE_H
#define READING_QUEUE_H

#include <stddef.h>
#include <stdint.h>

#include "slot_store.h"

// What a full buffer threw away to make room: the unsent readings of the oldest sector.
struct DropReport {
  uint32_t count = 0;  // readings dropped (0 means nothing was dropped)
  uint32_t firstBoot = 0;
  uint32_t firstSeq = 0;
  uint32_t lastBoot = 0;
  uint32_t lastSeq = 0;
};

enum class PushResult {
  kOk,
  kBodyTooLong,  // the body is longer than kSlotBodyMax
  kStoreError,   // the store refused a write or an erase
};

class ReadingQueue {
 public:
  explicit ReadingQueue(SlotStore& store);

  // Boot scan: reads every slot, finds the write head and the oldest unsent reading,
  // and counts slots that are damaged (a torn write or a bad CRC). Call once before anything else.
  void recover();

  // Stores one signed reading. When the head reaches a sector that still holds data, that sector is erased
  // and its unsent readings are dropped; `dropped` (optional) then says how many and their boot/seq range.
  PushResult push(const char* body, size_t bodyLen, const uint8_t sig[64], DropReport* dropped = nullptr);

  // Gives the oldest unsent reading as its rebuilt JWS (byte for byte the message that was signed) and its write index.
  // Repeats the same reading until markSent. Returns false when nothing is waiting or `out` is too small.
  bool peek(char* out, size_t outSize, size_t* outLen, uint32_t* writeIndex);

  // Marks the oldest unsent reading as sent (after its PUBACK). Returns false when writeIndex is not that reading.
  bool markSent(uint32_t writeIndex);

  // Unsent readings waiting.
  uint32_t size() const { return unsent_; }
  // Readings dropped by a full buffer since the queue was made.
  uint32_t droppedTotal() const { return droppedTotal_; }
  // Damaged slots found by the last recover().
  uint32_t damagedAtRecover() const { return damaged_; }

 private:
  SlotStore& store_;
  uint32_t head_;       // the next slot to write
  uint32_t tail_;       // the oldest slot that may still be unsent
  uint32_t nextIndex_;  // the write index the next push gets
  uint32_t unsent_;
  uint32_t droppedTotal_;
  uint32_t damaged_;

  bool eraseHeadSector(DropReport* dropped);
};

#endif
