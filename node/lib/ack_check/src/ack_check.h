// Checks the plain fields of a server ack against the node's own reading, free of Arduino code.
// The ack's signature is checked before these fields (ack_verify.h); this function trusts that
// the caller has already verified it and parsed the JSON.
#ifndef ACK_CHECK_H
#define ACK_CHECK_H

#include <stdint.h>

static const uint32_t kAckSeqWindow = 2;  // an ack counts for its own reading and the next two (15 s)

// The fields of an ack that the node looks at.
struct AckFields {
  const char* node;   // node id copied from the accepted reading
  uint32_t boot;      // boot counter copied from the accepted reading
  uint32_t seq;       // sequence number copied from the accepted reading
  const char* state;  // the server's state for this node, such as "ok" or "stale"
};

// Why an ack was or was not accepted. REF OK needs Ok. BadFormat and BadSignature come from verifyAck
// (ack_verify.h), the rest from checkAckFields.
enum class AckVerdict { Ok, BadFormat, BadSignature, WrongNode, OldBoot, SeqOutOfWindow, NotOk };

// Checks, in this order: node equals myNode, boot equals myBoot, seq is at most 2 behind mySeq
// (mySeq - 2 to mySeq), and state is "ok". Returns the first check that fails, or Ok.
AckVerdict checkAckFields(const AckFields& ack, const char* myNode, uint32_t myBoot,
                          uint32_t mySeq);

#endif
