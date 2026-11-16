// The newest verified ack and the REF line (see ref_tracker.h).
#include "ref_tracker.h"

#include <string.h>

// Keeps `ack` if it is for this boot and at least as new as the held one.
void RefTracker::keep(const ParsedAck& ack, uint32_t myBoot) {
  if (ack.boot != myBoot) return;
  if (have_ && held_.boot == myBoot && ack.seq < held_.seq) return;
  held_ = ack;
  have_ = true;
}

// REF OK needs a held ack that passes every field check.
bool RefTracker::refOk(const char* myNode, uint32_t myBoot, uint32_t mySeq) const {
  return have_ && checkAckFields(fieldsOf(held_), myNode, myBoot, mySeq) == AckVerdict::Ok;
}

// Picks the REF line from the field check's verdict; the state is copied in capitals.
void RefTracker::refLine(const char* myNode, uint32_t myBoot, uint32_t mySeq, char out[kRefWordMax]) const {
  AckVerdict v = have_ ? checkAckFields(fieldsOf(held_), myNode, myBoot, mySeq) : AckVerdict::WrongNode;
  if (v == AckVerdict::Ok) {
    strcpy(out, "REF OK");
  } else if (v == AckVerdict::NotOk) {
    size_t i = 0;
    for (; held_.state[i] != '\0' && i + 1 < kRefWordMax; ++i) out[i] = held_.state[i] - 'a' + 'A';
    out[i] = '\0';
  } else {
    strcpy(out, "NO ACK");
  }
}
