// Encodes and decodes the arm record as one block of bytes.
#include "arm_record.h"

#include <string.h>

static const uint8_t kVersion = 1;

void encodeArmRecord(const ArmRecord& record, uint8_t out[kArmRecordBytes]) {
  out[0] = kVersion;
  out[1] = record.armed ? 1 : 0;
  out[2] = record.tamper ? 1 : 0;
  memcpy(out + 3, &record.refX, sizeof(float));
  memcpy(out + 7, &record.refY, sizeof(float));
  memcpy(out + 11, &record.refZ, sizeof(float));
}

bool decodeArmRecord(const uint8_t* in, size_t len, ArmRecord& out) {
  if (len != kArmRecordBytes || in[0] != kVersion || in[1] > 1 || in[2] > 1) {
    return false;
  }
  out.armed = in[1] == 1;
  out.tamper = in[2] == 1;
  memcpy(&out.refX, in + 3, sizeof(float));
  memcpy(&out.refY, in + 7, sizeof(float));
  memcpy(&out.refZ, in + 11, sizeof(float));
  return true;
}
