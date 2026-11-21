// Checks a server ack end to end (docs/data-schema.md, "Signing" and "Ack"), free of Arduino code so the same
// code is tested on the host: the compact JWS shape and fixed header, the ES256 signature against the server's
// key with SHA-256 and micro-ecc, the body's exact layout, then the fields (ack_check.h).
#ifndef ACK_VERIFY_H
#define ACK_VERIFY_H

#include <stddef.h>
#include <stdint.h>

#include "ack_check.h"

static const size_t kAckIdMax = 16;  // the longest node id or state word accepted

// An ack's fields, copied out of its body.
struct ParsedAck {
  char node[kAckIdMax + 1];   // node id: lowercase letters, digits and '-'
  uint32_t boot;              // boot counter copied from the accepted reading
  uint32_t seq;               // seq copied from the accepted reading
  char state[kAckIdMax + 1];  // the server's state word: lowercase letters, such as "ok" or "stale"
};

// Reads a body laid out exactly as the server writes it, {"v":1,"node":"..","boot":N,"seq":N,"state":".."},
// with no spaces, keys in that order, v equal to 1, and boot and seq as 32-bit numbers with no leading zeros.
// The server is the only signer, so anything else is refused rather than parsed loosely. Returns false then.
bool parseAckBody(const char* body, size_t len, ParsedAck* out);

// Checks the message's shape, header and signature, then reads the body into *out. Returns Ok, BadFormat
// (shape, header, base64url, signature length or body layout) or BadSignature. *out is filled only on Ok.
AckVerdict verifyAck(const char* msg, size_t len, const uint8_t serverXy[64], ParsedAck* out);

// The ack's fields as checkAckFields takes them; they point into `ack`.
AckFields fieldsOf(const ParsedAck& ack);

// verifyAck, then checkAckFields against the node's own id, boot and current seq. REF OK needs Ok.
AckVerdict checkAck(const char* msg, size_t len, const uint8_t serverXy[64], const char* myNode, uint32_t myBoot,
                    uint32_t mySeq);

#endif
