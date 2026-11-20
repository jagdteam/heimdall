#include "reading_queue.h"

#include <string.h>

#include "jws.h"

namespace {

// CRC-16/CCITT-FALSE (poly 0x1021, start 0xFFFF).
uint16_t crc16(const uint8_t* data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; i++) {
    crc ^= static_cast<uint16_t>(data[i]) << 8;
    for (int b = 0; b < 8; b++) {
      crc = (crc & 0x8000) ? static_cast<uint16_t>((crc << 1) ^ 0x1021) : static_cast<uint16_t>(crc << 1);
    }
  }
  return crc;
}

uint32_t readU32(const uint8_t* p) {
  return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8) | (static_cast<uint32_t>(p[2]) << 16) |
         (static_cast<uint32_t>(p[3]) << 24);
}

void writeU32(uint8_t* p, uint32_t v) {
  p[0] = static_cast<uint8_t>(v);
  p[1] = static_cast<uint8_t>(v >> 8);
  p[2] = static_cast<uint8_t>(v >> 16);
  p[3] = static_cast<uint8_t>(v >> 24);
}

size_t bodyLenOf(const uint8_t* slot) {
  return static_cast<size_t>(slot[1]) | (static_cast<size_t>(slot[2]) << 8);
}

// True when the slot holds a written or sent reading whose length and CRC check out.
bool slotValid(const uint8_t* slot) {
  if (slot[0] != kStateWritten && slot[0] != kStateSent) {
    return false;
  }
  size_t len = bodyLenOf(slot);
  if (len > kSlotBodyMax) {
    return false;
  }
  uint16_t stored = static_cast<uint16_t>(slot[3] | (slot[4] << 8));
  return crc16(slot + 5, kSlotBodyOffset - 5 + len) == stored;
}

// Reads the unsigned number after `"key":` in the body (not NUL-terminated); false when it is not there.
bool jsonUint(const uint8_t* body, size_t len, const char* key, uint32_t* out) {
  char pat[16];
  size_t plen = 0;
  pat[plen++] = '"';
  for (const char* k = key; *k != '\0' && plen < sizeof(pat) - 3; k++) {
    pat[plen++] = *k;
  }
  pat[plen++] = '"';
  pat[plen++] = ':';
  for (size_t i = 0; i + plen < len; i++) {
    if (memcmp(body + i, pat, plen) != 0) {
      continue;
    }
    size_t j = i + plen;
    uint32_t v = 0;
    bool any = false;
    while (j < len && body[j] >= '0' && body[j] <= '9') {
      v = v * 10 + static_cast<uint32_t>(body[j] - '0');
      any = true;
      j++;
    }
    *out = v;
    return any;
  }
  return false;
}

}  // namespace

ReadingQueue::ReadingQueue(SlotStore& store)
    : store_(store), head_(0), tail_(0), nextIndex_(0), unsent_(0), droppedTotal_(0), damaged_(0) {}

void ReadingQueue::recover() {
  head_ = 0;
  tail_ = 0;
  nextIndex_ = 0;
  unsent_ = 0;
  damaged_ = 0;
  uint32_t count = store_.slotCount();
  uint8_t buf[kSlotSize];
  bool haveMax = false;
  uint32_t maxIndex = 0;
  uint32_t maxSlot = 0;
  bool haveOldest = false;
  uint32_t oldestIndex = 0;
  uint32_t oldestSlot = 0;
  for (uint32_t s = 0; s < count; s++) {
    if (!store_.read(s, buf) || buf[0] == kStateErased) {
      continue;
    }
    if (!slotValid(buf)) {
      damaged_++;
      continue;
    }
    uint32_t idx = readU32(buf + 5);
    if (!haveMax || idx > maxIndex) {
      haveMax = true;
      maxIndex = idx;
      maxSlot = s;
    }
    if (buf[0] == kStateWritten) {
      unsent_++;
      if (!haveOldest || idx < oldestIndex) {
        haveOldest = true;
        oldestIndex = idx;
        oldestSlot = s;
      }
    }
  }
  if (haveMax) {
    nextIndex_ = maxIndex + 1;
    head_ = (maxSlot + 1) % count;
  }
  tail_ = haveOldest ? oldestSlot : head_;
}

// Erases the sector the head sits in, counting the unsent readings it loses.
bool ReadingQueue::eraseHeadSector(DropReport* dropped) {
  uint32_t sector = head_ / kSlotsPerSector;
  uint32_t first = sector * kSlotsPerSector;
  uint8_t buf[kSlotSize];
  DropReport rep;
  uint32_t lowIdx = 0;
  uint32_t highIdx = 0;
  for (uint32_t s = first; s < first + kSlotsPerSector; s++) {
    if (!store_.read(s, buf) || buf[0] != kStateWritten || !slotValid(buf)) {
      continue;
    }
    uint32_t idx = readU32(buf + 5);
    uint32_t boot = 0;
    uint32_t seq = 0;
    jsonUint(buf + kSlotBodyOffset, bodyLenOf(buf), "boot", &boot);
    jsonUint(buf + kSlotBodyOffset, bodyLenOf(buf), "seq", &seq);
    if (rep.count == 0 || idx < lowIdx) {
      lowIdx = idx;
      rep.firstBoot = boot;
      rep.firstSeq = seq;
    }
    if (rep.count == 0 || idx > highIdx) {
      highIdx = idx;
      rep.lastBoot = boot;
      rep.lastSeq = seq;
    }
    rep.count++;
  }
  if (!store_.eraseSector(sector)) {
    return false;
  }
  unsent_ -= rep.count;
  droppedTotal_ += rep.count;
  if (tail_ / kSlotsPerSector == sector) {
    // the oldest data now starts in the next sector, or nothing is left
    uint32_t next = (first + kSlotsPerSector) % store_.slotCount();
    tail_ = (unsent_ == 0) ? head_ : next;
  }
  if (dropped != nullptr) {
    *dropped = rep;
  }
  return true;
}

PushResult ReadingQueue::push(const char* body, size_t bodyLen, const uint8_t sig[64], DropReport* dropped) {
  if (dropped != nullptr) {
    *dropped = DropReport();
  }
  if (bodyLen > kSlotBodyMax) {
    return PushResult::kBodyTooLong;
  }
  uint32_t count = store_.slotCount();
  uint8_t buf[kSlotSize];
  // Step over leftovers inside a sector (a torn write the boot scan skipped); they are erased with the sector.
  while (head_ % kSlotsPerSector != 0) {
    if (!store_.read(head_, buf)) {
      return PushResult::kStoreError;
    }
    if (buf[0] == kStateErased) {
      break;
    }
    head_ = (head_ + 1) % count;
  }
  if (head_ % kSlotsPerSector == 0) {
    if (!store_.read(head_, buf)) {
      return PushResult::kStoreError;
    }
    if (buf[0] != kStateErased && !eraseHeadSector(dropped)) {
      return PushResult::kStoreError;
    }
  }
  memset(buf, 0xFF, sizeof(buf));
  buf[0] = kStateWritten;
  buf[1] = static_cast<uint8_t>(bodyLen & 0xFF);
  buf[2] = static_cast<uint8_t>(bodyLen >> 8);
  writeU32(buf + 5, nextIndex_);
  memcpy(buf + kSlotSigOffset, sig, 64);
  memcpy(buf + kSlotBodyOffset, body, bodyLen);
  uint16_t crc = crc16(buf + 5, kSlotBodyOffset - 5 + bodyLen);
  buf[3] = static_cast<uint8_t>(crc & 0xFF);
  buf[4] = static_cast<uint8_t>(crc >> 8);
  if (!store_.write(head_, buf)) {
    return PushResult::kStoreError;
  }
  if (unsent_ == 0) {
    tail_ = head_;
  }
  unsent_++;
  nextIndex_++;
  head_ = (head_ + 1) % count;
  return PushResult::kOk;
}

bool ReadingQueue::peek(char* out, size_t outSize, size_t* outLen, uint32_t* writeIndex) {
  uint32_t count = store_.slotCount();
  uint8_t buf[kSlotSize];
  while (tail_ != head_) {
    if (!store_.read(tail_, buf)) {
      return false;
    }
    if (buf[0] == kStateWritten && slotValid(buf)) {
      break;
    }
    tail_ = (tail_ + 1) % count;  // sent, damaged or erased: not waiting
  }
  if (tail_ == head_ || unsent_ == 0) {
    return false;
  }
  size_t bodyLen = bodyLenOf(buf);
  char input[kJwsMax];
  size_t inLen = jwsSigningInput(reinterpret_cast<const char*>(buf + kSlotBodyOffset), bodyLen, input, sizeof(input));
  if (inLen == 0) {
    return false;
  }
  size_t n = jwsCompact(input, inLen, buf + kSlotSigOffset, out, outSize);
  if (n == 0) {
    return false;
  }
  *outLen = n;
  *writeIndex = readU32(buf + 5);
  return true;
}

bool ReadingQueue::markSent(uint32_t writeIndex) {
  uint8_t buf[kSlotSize];
  if (unsent_ == 0 || tail_ == head_ || !store_.read(tail_, buf)) {
    return false;
  }
  if (buf[0] != kStateWritten || !slotValid(buf) || readU32(buf + 5) != writeIndex) {
    return false;
  }
  if (!store_.markSent(tail_)) {
    return false;
  }
  unsent_--;
  tail_ = (tail_ + 1) % store_.slotCount();
  return true;
}
