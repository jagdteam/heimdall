import { crc16, crc8 } from "./crc";

export interface PacketFields {
  type: number;
  id: number;
  seq: number;
  payload: Uint8Array;
}

export type ParseResult = ({ ok: true } & PacketFields) | { ok: false; reason: string };

const HEADER = 9;
const MIN_LEN = 11;

/** Build a binary packet: start byte, length, header CRC8, type, id, sequence, payload and a trailing CRC16. */
export function buildPacket(p: PacketFields): Uint8Array {
  const total = MIN_LEN + p.payload.length;
  const out = new Uint8Array(total);
  const dv = new DataView(out.buffer);
  out[0] = 0xcc;
  dv.setUint16(1, (total << 3) & 0xffff, true);
  out[3] = crc8(out.subarray(0, 3));
  out[4] = p.type & 0xff;
  dv.setUint16(5, p.id & 0xffff, true);
  dv.setUint16(7, p.seq & 0xffff, true);
  out.set(p.payload, HEADER);
  dv.setUint16(total - 2, crc16(out.subarray(0, total - 2)), true);
  return out;
}

/** Check a packet's start byte, length and both CRCs; return its fields, or the reason it was rejected. */
export function parsePacket(buf: Uint8Array): ParseResult {
  if (buf.length < MIN_LEN) return { ok: false, reason: `too short (${buf.length} bytes)` };
  if (buf[0] !== 0xcc) return { ok: false, reason: `bad start byte 0x${buf[0]!.toString(16)}` };
  const dv = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  const total = dv.getUint16(1, true) >> 3;
  if (total !== buf.length) return { ok: false, reason: `length mismatch (header ${total}, got ${buf.length})` };
  if (crc8(buf.subarray(0, 3)) !== buf[3]) return { ok: false, reason: "bad crc8" };
  if (crc16(buf.subarray(0, total - 2)) !== dv.getUint16(total - 2, true)) return { ok: false, reason: "bad crc16" };
  return {
    ok: true,
    type: buf[4]!,
    id: dv.getUint16(5, true),
    seq: dv.getUint16(7, true),
    payload: buf.slice(HEADER, total - 2),
  };
}
