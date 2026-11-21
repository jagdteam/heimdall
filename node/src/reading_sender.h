// Puts every signed reading through the flash queue and sends them oldest first, one in flight.
#ifndef READING_SENDER_H
#define READING_SENDER_H

#include <reading_queue.h>
#include <stdint.h>

#include "flash_slot_store.h"
#include "mqtt_link.h"

class ReadingSender {
 public:
  ReadingSender() : queue_(store_) {}

  // Opens the flash store and scans it (recover). Prints the QUEUE line and, when slots are damaged, a WARNING.
  // When the store is missing, push() refuses every reading with an ERROR.
  void begin();

  // Stores one signed reading (body JSON, raw 64-byte signature) and prints the QUEUED line.
  // Prints the buffer-full WARNING when the oldest readings were dropped to make room.
  void queue(const char* body, uint32_t boot, uint32_t seq, const uint8_t sig[64]);

  // Call every loop pass: marks the reading sent when its PUBACK came, and publishes the oldest
  // waiting reading when connected and nothing is in flight. Returns at once.
  void update(MqttLink& link, uint32_t nowMs);

 private:
  FlashSlotStore store_;
  ReadingQueue queue_;
  bool storeReady_ = false;
  bool inFlightValid_ = false;   // a reading published and not yet PUBACKed
  uint32_t inFlightIndex_ = 0;   // its write index
};

#endif
