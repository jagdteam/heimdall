import { crc8 } from "./crc";

// Log data (id 0x1051): 1 leading byte, then records from pos 1:
// [0]=0x55, [1-2] length LE (incl. header + 2 trailing CRC bytes), [3] CRC8, [4-5] record ID LE,
// [6-9] tick LE, [10..] payload (length-12). XOR key = record byte 6; payload bytes XORed from offset 10.

export const LOG_MVO_ID = 0x1d;
export const LOG_IMU_ID = 0x0800;

export interface LogRecord {
  id: number;
  tick: number;
  payload: Uint8Array; // after XOR
}

/** Split a log data payload into records, each with its XOR-decoded payload; stops at the first malformed record. */
export function decodeLogData(data: Uint8Array): LogRecord[] {
  const out: LogRecord[] = [];
  let pos = 1;
  while (pos + 12 <= data.length) {
    if (data[pos] !== 0x55) break;
    const len = data[pos + 1]! | (data[pos + 2]! << 8);
    if (len < 12 || pos + len > data.length) break;
    const rec = data.subarray(pos, pos + len);
    const key = rec[6]!;
    const payload = new Uint8Array(len - 12);
    for (let i = 0; i < payload.length; i++) payload[i] = rec[10 + i]! ^ key;
    const tick = (rec[6]! | (rec[7]! << 8) | (rec[8]! << 16) | (rec[9]! << 24)) >>> 0;
    out.push({ id: rec[4]! | (rec[5]! << 8), tick, payload });
    pos += len;
  }
  return out;
}

/**
 * Inverse of decodeLogData, for tests and the fake drone. The XOR key is record byte 6 (low byte of
 * the tick), so `xorKey` overrides the tick's low byte when given. The record CRC8 (byte 3) is
 * computed over bytes 0-2 and the 2 trailing CRC bytes are zero: the spec does not say what they
 * cover, and decodeLogData does not verify either.
 */
export function encodeLogData(records: LogRecord[], xorKey?: number): Uint8Array {
  const parts: Uint8Array[] = [Uint8Array.of(0)];
  for (const r of records) {
    const len = 12 + r.payload.length;
    const rec = new Uint8Array(len);
    rec[0] = 0x55;
    rec[1] = len & 0xff;
    rec[2] = (len >> 8) & 0xff;
    rec[3] = crc8(rec.subarray(0, 3));
    rec[4] = r.id & 0xff;
    rec[5] = (r.id >> 8) & 0xff;
    const tick = xorKey === undefined ? r.tick : ((r.tick & ~0xff) | (xorKey & 0xff)) >>> 0;
    rec[6] = tick & 0xff;
    rec[7] = (tick >>> 8) & 0xff;
    rec[8] = (tick >>> 16) & 0xff;
    rec[9] = (tick >>> 24) & 0xff;
    const key = rec[6]!;
    for (let i = 0; i < r.payload.length; i++) rec[10 + i] = r.payload[i]! ^ key;
    parts.push(rec);
  }
  return Buffer.concat(parts);
}

export interface Mvo {
  count: number;
  /** raw int16, unscaled (TelloPy divides by 100; we do not assume that) */
  vx: number;
  vy: number;
  vz: number;
  // Position float32 x3 in byte order. Axis order is DISPUTED between sources
  // (x,y,z vs Y,X,Z), units unconfirmed (forum: cm), so these are neutral names.
  pos_a: number;
  pos_b: number;
  pos_c: number;
  uncertainty: number;
}

/** Decode an MVO (downward vision) record of at least 24 bytes; undefined when it is too short. */
export function decodeMvo(p: Uint8Array): Mvo | undefined {
  if (p.length < 24) return undefined;
  const dv = new DataView(p.buffer, p.byteOffset, p.byteLength);
  return {
    count: dv.getUint16(0, true),
    vx: dv.getInt16(2, true),
    vy: dv.getInt16(4, true),
    vz: dv.getInt16(6, true),
    pos_a: dv.getFloat32(8, true),
    pos_b: dv.getFloat32(12, true),
    pos_c: dv.getFloat32(16, true),
    uncertainty: dv.getFloat32(20, true),
  };
}

export interface Imu {
  accel: [number, number, number];
  gyro: [number, number, number];
  quat: [number, number, number, number]; // w, x, y, z
  linear_accel: [number, number, number];
  velocity: [number, number, number];
  temperature: number; // int16 / 100
}

/** Decode an IMU record of at least 108 bytes; undefined when it is too short. */
export function decodeImu(p: Uint8Array): Imu | undefined {
  if (p.length < 108) return undefined;
  const dv = new DataView(p.buffer, p.byteOffset, p.byteLength);
  /** Read three little-endian floats starting at offset o. */
  const f3 = (o: number): [number, number, number] => [
    dv.getFloat32(o, true),
    dv.getFloat32(o + 4, true),
    dv.getFloat32(o + 8, true),
  ];
  return {
    accel: f3(20),
    gyro: f3(32),
    quat: [dv.getFloat32(48, true), dv.getFloat32(52, true), dv.getFloat32(56, true), dv.getFloat32(60, true)],
    linear_accel: f3(64),
    velocity: f3(76),
    temperature: dv.getInt16(106, true) / 100,
  };
}
