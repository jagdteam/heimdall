// CRC8: init 0x77, reflected poly 0x8C (0x31). CRC16: init 0x3692, reflected 0x8408 (0x1021). No final xor.

/** Build the 256-entry lookup table for an 8-bit CRC from its reflected polynomial, as the spec gives it. */
function makeTable8(poly: number): Uint8Array {
  const t = new Uint8Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = c & 1 ? (c >>> 1) ^ poly : c >>> 1;
    t[i] = c & 0xff;
  }
  return t;
}

/** Build the 256-entry table for a reflected 16-bit CRC with the given polynomial. */
function makeTable16(poly: number): Uint16Array {
  const t = new Uint16Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = c & 1 ? (c >>> 1) ^ poly : c >>> 1;
    t[i] = c & 0xffff;
  }
  return t;
}

const T8 = makeTable8(0x8c);
const T16 = makeTable16(0x8408);

// Sanity check against the first table entries quoted in the spec.
const SPEC8 = [0x00, 0x5e, 0xbc, 0xe2, 0x61, 0x3f, 0xdd, 0x83];
const SPEC16 = [0x0000, 0x1189, 0x2312, 0x329b, 0x4624, 0x57ad, 0x6536, 0x74bf];
SPEC8.forEach((v, i) => {
  if (T8[i] !== v) throw new Error(`crc8 table entry ${i} mismatch`);
});
SPEC16.forEach((v, i) => {
  if (T16[i] !== v) throw new Error(`crc16 table entry ${i} mismatch`);
});

/** CRC-8 of the bytes (start value 0x77), used for the packet header. */
export function crc8(data: Uint8Array): number {
  let crc = 0x77;
  for (const b of data) crc = T8[(crc ^ b) & 0xff]!;
  return crc;
}

/** CRC-16 of the bytes (start value 0x3692), used for the whole packet. */
export function crc16(data: Uint8Array): number {
  let crc = 0x3692;
  for (const b of data) crc = (T16[(crc ^ b) & 0xff]! ^ (crc >>> 8)) & 0xffff;
  return crc;
}
