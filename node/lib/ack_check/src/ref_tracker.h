// Holds the newest verified ack and says whether REF OK is on and what the OLED's REF line shows, free of
// Arduino code so it is tested on the host (docs/data-schema.md, "Ack").
#ifndef REF_TRACKER_H
#define REF_TRACKER_H

#include <stdint.h>

#include "ack_verify.h"

static const unsigned kRefWordMax = kAckIdMax + 1;  // the REF line plus its NUL: a state word in capitals

// Keeps one ack: the newest by (boot, seq). Feed it only acks that verifyAck passed.
class RefTracker {
 public:
  // Keeps `ack` only when it is for the node's current boot and not older than the one held, so a late
  // ack, or one left over from an earlier boot, never replaces a newer one.
  void keep(const ParsedAck& ack, uint32_t myBoot);

  // True while the held ack passes checkAckFields for this node, boot and current seq.
  bool refOk(const char* myNode, uint32_t myBoot, uint32_t mySeq) const;

  // Writes the REF line: "REF OK"; the held ack's state in capitals (such as "STALE") when only its state
  // fails; or "NO ACK" when there is no ack for this node, boot and seq window. Not named word(): Arduino.h
  // defines word() as a macro.
  void refLine(const char* myNode, uint32_t myBoot, uint32_t mySeq, char out[kRefWordMax]) const;

 private:
  ParsedAck held_ = {};
  bool have_ = false;
};

#endif
