#include "ack_check.h"

#include <string.h>

// Returns the first failing check, or Ok. See ack_check.h for the rules.
AckVerdict checkAckFields(const AckFields& ack, const char* myNode, uint32_t myBoot,
                          uint32_t mySeq) {
  if (ack.node == nullptr || myNode == nullptr || strcmp(ack.node, myNode) != 0) {
    return AckVerdict::WrongNode;
  }
  if (ack.boot != myBoot) {
    return AckVerdict::OldBoot;
  }
  // Compare as "ahead" and "distance behind" so a small mySeq cannot underflow.
  if (ack.seq > mySeq || mySeq - ack.seq > kAckSeqWindow) {
    return AckVerdict::SeqOutOfWindow;
  }
  if (ack.state == nullptr || strcmp(ack.state, "ok") != 0) {
    return AckVerdict::NotOk;
  }
  return AckVerdict::Ok;
}
