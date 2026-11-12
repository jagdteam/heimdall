// The arm state as one fixed block of bytes, free of Arduino code so it is tested on the host.
#ifndef ARM_RECORD_H
#define ARM_RECORD_H

#include <stddef.h>
#include <stdint.h>

// Armed, tamper and the gravity reference taken at arming.
struct ArmRecord {
  bool armed = false;
  bool tamper = false;
  float refX = 0.0f;
  float refY = 0.0f;
  float refZ = 0.0f;
};

// Size of the encoded block: version (1 byte), armed (1), tamper (1), then three floats (12).
const size_t kArmRecordBytes = 15;

// Writes the record into out: byte 0 is the version (1), byte 1 armed (0 or 1), byte 2 tamper
// (0 or 1), bytes 3 to 14 refX, refY and refZ as raw floats.
void encodeArmRecord(const ArmRecord& record, uint8_t out[kArmRecordBytes]);

// Reads a record from len bytes at in. Returns false, leaving out alone, when len is not
// kArmRecordBytes, the version is not 1, or a flag byte is not 0 or 1.
bool decodeArmRecord(const uint8_t* in, size_t len, ArmRecord& out);

#endif
