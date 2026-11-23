// The end-to-end ack check (see ack_verify.h).
#include "ack_verify.h"

#include <base64url.h>
#include <jws.h>
#include <sha256.h>
#include <string.h>
#include <uECC.h>

static const size_t kAckBodyMax = 128;  // the longest decoded body accepted; the schema's example is 58 bytes

// A read position in a body and its end.
struct Cursor {
  const char* p;
  const char* end;
};

// Consumes `text` exactly, or returns false.
static bool literal(Cursor& c, const char* text) {
  size_t n = strlen(text);
  if (static_cast<size_t>(c.end - c.p) < n || memcmp(c.p, text, n) != 0) return false;
  c.p += n;
  return true;
}

// True for the characters a node id may hold (lowercase letters, digits, '-') or, with stateWord, a state may.
static bool wordChar(char ch, bool stateWord) {
  if (ch >= 'a' && ch <= 'z') return true;
  if (stateWord) return false;
  return (ch >= '0' && ch <= '9') || ch == '-';
}

// Copies 1 to kAckIdMax word characters into `out` plus a NUL; the closing quote is left for literal().
static bool word(Cursor& c, char* out, bool stateWord) {
  size_t n = 0;
  while (c.p < c.end && wordChar(*c.p, stateWord)) {
    if (n == kAckIdMax) return false;
    out[n++] = *c.p++;
  }
  out[n] = '\0';
  return n > 0;
}

// Reads a 32-bit unsigned decimal with no sign and no leading zero (a lone "0" is fine).
static bool number(Cursor& c, uint32_t* out) {
  const char* start = c.p;
  uint64_t v = 0;
  while (c.p < c.end && *c.p >= '0' && *c.p <= '9') {
    v = v * 10 + static_cast<uint64_t>(*c.p++ - '0');
    if (v > 0xFFFFFFFFu) return false;
  }
  size_t digits = static_cast<size_t>(c.p - start);
  if (digits == 0 || (digits > 1 && *start == '0')) return false;
  *out = static_cast<uint32_t>(v);
  return true;
}

// Reads the exact layout the server writes; see ack_verify.h.
bool parseAckBody(const char* body, size_t len, ParsedAck* out) {
  Cursor c = {body, body + len};
  ParsedAck a;
  bool ok = literal(c, "{\"v\":1,\"node\":\"") && word(c, a.node, false) && literal(c, "\",\"boot\":") &&
            number(c, &a.boot) && literal(c, ",\"seq\":") && number(c, &a.seq) &&
            literal(c, ",\"state\":\"") && word(c, a.state, true) && literal(c, "\"}") && c.p == c.end;
  if (ok) *out = a;
  return ok;
}

// Splits header.body.signature, checks the fixed header and the signature against SHA-256 of "header.body",
// and only then reads the body, so nothing unsigned is ever parsed.
AckVerdict verifyAck(const char* msg, size_t len, const uint8_t serverXy[64], ParsedAck* out) {
  const char* end = msg + len;
  const char* dot1 = static_cast<const char*>(memchr(msg, '.', len));
  if (dot1 == nullptr) return AckVerdict::BadFormat;
  const char* dot2 = static_cast<const char*>(memchr(dot1 + 1, '.', end - (dot1 + 1)));
  if (dot2 == nullptr || memchr(dot2 + 1, '.', end - (dot2 + 1)) != nullptr) return AckVerdict::BadFormat;
  size_t headerLen = static_cast<size_t>(dot1 - msg);
  if (headerLen != strlen(kJwsHeader) || memcmp(msg, kJwsHeader, headerLen) != 0) return AckVerdict::BadFormat;
  uint8_t sig[64];
  size_t sigLen = 0;
  if (!base64urlDecode(dot2 + 1, end - (dot2 + 1), sig, sizeof(sig), &sigLen) || sigLen != 64) {
    return AckVerdict::BadFormat;
  }
  char body[kAckBodyMax];
  size_t bodyLen = 0;
  if (!base64urlDecode(dot1 + 1, dot2 - (dot1 + 1), reinterpret_cast<uint8_t*>(body), sizeof(body), &bodyLen)) {
    return AckVerdict::BadFormat;
  }
  uint8_t hash[32];
  sha256(reinterpret_cast<const uint8_t*>(msg), static_cast<size_t>(dot2 - msg), hash);
  if (uECC_verify(serverXy, hash, sizeof(hash), sig, uECC_secp256r1()) != 1) return AckVerdict::BadSignature;
  return parseAckBody(body, bodyLen, out) ? AckVerdict::Ok : AckVerdict::BadFormat;
}

// Points the field view into the parsed ack.
AckFields fieldsOf(const ParsedAck& ack) { return AckFields{ack.node, ack.boot, ack.seq, ack.state}; }

// The signature and layout first, then the fields against the node's own state.
AckVerdict checkAck(const char* msg, size_t len, const uint8_t serverXy[64], const char* myNode, uint32_t myBoot,
                    uint32_t mySeq) {
  ParsedAck ack;
  AckVerdict v = verifyAck(msg, len, serverXy, &ack);
  if (v != AckVerdict::Ok) return v;
  return checkAckFields(fieldsOf(ack), myNode, myBoot, mySeq);
}
