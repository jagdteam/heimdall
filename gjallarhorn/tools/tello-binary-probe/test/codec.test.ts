import { describe, expect, it } from "vitest";
import { crc16, crc8 } from "../src/crc";
import { buildPacket, parsePacket } from "../src/packet";
import { neutralStickPayload } from "../src/stick";
import { decodeFlightStatus } from "../src/flight-status";
import { decodeImu, decodeLogData, decodeMvo, encodeLogData } from "../src/log";

const hex = (b: Uint8Array) => Buffer.from(b).toString("hex");

describe("packet codec", () => {
  it("rebuilds the spec takeoff vectors byte-exact (build only)", () => {
    expect(hex(buildPacket({ type: 0x68, id: 0x54, seq: 0x01e4, payload: new Uint8Array(0) }))).toBe(
      "cc58007c685400e401c216",
    );
    expect(hex(buildPacket({ type: 0x68, id: 0x54, seq: 1, payload: new Uint8Array(0) }))).toBe(
      "cc58007c68540001006a90",
    );
  });

  it("crc8 / crc16 match the spec vectors", () => {
    expect(crc8(Uint8Array.from([0xcc, 0x58, 0x00]))).toBe(0x7c);
    const body = Buffer.from("cc58007c685400e401", "hex");
    expect(crc16(body)).toBe(0x16c2);
  });

  it("round-trips parse(build(x))", () => {
    const payload = Uint8Array.from([1, 2, 3, 4, 5]);
    const r = parsePacket(buildPacket({ type: 0x60, id: 0x1051, seq: 777, payload }));
    expect(r.ok).toBe(true);
    if (r.ok) {
      expect(r.type).toBe(0x60);
      expect(r.id).toBe(0x1051);
      expect(r.seq).toBe(777);
      expect(Array.from(r.payload)).toEqual([1, 2, 3, 4, 5]);
    }
  });

  it("detects bad CRC and bad length", () => {
    const good = buildPacket({ type: 0x60, id: 0x50, seq: 1, payload: Uint8Array.from([9, 9]) });
    const badBody = Uint8Array.from(good);
    badBody[9] = 0;
    const a = parsePacket(badBody);
    expect(a.ok).toBe(false);
    if (!a.ok) expect(a.reason).toMatch(/crc16/i);
    const badHead = Uint8Array.from(good);
    badHead[3] = (badHead[3]! ^ 0xff) & 0xff;
    const b = parsePacket(badHead);
    expect(b.ok).toBe(false);
    if (!b.ok) expect(b.reason).toMatch(/crc8/i);
    const c = parsePacket(good.subarray(0, good.length - 1));
    expect(c.ok).toBe(false);
    if (!c.ok) expect(c.reason).toMatch(/length/i);
    expect(parsePacket(Uint8Array.from([1, 2, 3])).ok).toBe(false);
    expect(parsePacket(Uint8Array.from([0xaa, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])).ok).toBe(false);
  });
});

describe("neutral stick", () => {
  it("packs 1024 x4 in 11-bit fields, fast flag 0, timestamp bytes", () => {
    const p = neutralStickPayload(new Date(2026, 0, 1, 13, 45, 59, 0x1234 % 1000));
    expect(p.length).toBe(11);
    let v = 0n;
    for (let i = 0; i < 6; i++) v |= BigInt(p[i]!) << BigInt(8 * i);
    const field = (n: number) => Number((v >> BigInt(11 * n)) & 0x7ffn);
    expect([field(0), field(1), field(2), field(3)]).toEqual([1024, 1024, 1024, 1024]);
    expect(Number((v >> 44n) & 1n)).toBe(0);
    expect(p[6]).toBe(13);
    expect(p[7]).toBe(45);
    expect(p[8]).toBe(59);
    expect(p[9]! | (p[10]! << 8)).toBe(0x1234 % 1000);
  });
});

describe("flight status", () => {
  it("decodes fields and flags, keeps raw", () => {
    const b = new Uint8Array(24);
    const dv = new DataView(b.buffer);
    dv.setInt16(0, 12, true);
    dv.setInt16(8, 300, true);
    b[10] = 0b00000101; // imu + down_visual
    b[12] = 87;
    b[17] = 0b00000001; // flying
    const s = decodeFlightStatus(b)!;
    expect(s.height_dm).toBe(12);
    expect(s.fly_time).toBe(300);
    expect(s.flags.imu).toBe(true);
    expect(s.flags.pressure).toBe(false);
    expect(s.flags.down_visual).toBe(true);
    expect(s.battery_pct).toBe(87);
    expect(s.state_flags.flying).toBe(true);
    expect(s.state_flags.on_ground).toBe(false);
    expect(s.raw_hex.length).toBe(48);
    expect(decodeFlightStatus(new Uint8Array(10))).toBeUndefined();
  });
});

describe("log stream", () => {
  it("decodes an XOR-encoded MVO record back to the encoded values", () => {
    const mvo = new Uint8Array(24 + 60);
    const dv = new DataView(mvo.buffer);
    dv.setUint16(0, 42, true);
    dv.setInt16(2, -5, true);
    dv.setInt16(4, 7, true);
    dv.setInt16(6, 9, true);
    dv.setFloat32(8, 1.5, true);
    dv.setFloat32(12, -2.25, true);
    dv.setFloat32(16, 0.5, true);
    dv.setFloat32(20, 0.125, true);
    const data = encodeLogData([
      { id: 0x1d, tick: 1000, payload: mvo },
      { id: 0x0800, tick: 1001, payload: new Uint8Array(108) },
    ]);
    const recs = decodeLogData(data);
    expect(recs.map((r) => r.id)).toEqual([0x1d, 0x0800]);
    expect(recs[0]!.tick).toBe(1000);
    expect(hex(recs[0]!.payload)).toBe(hex(mvo));
    const m = decodeMvo(recs[0]!.payload)!;
    expect(m).toMatchObject({ count: 42, vx: -5, vy: 7, vz: 9, pos_a: 1.5, pos_b: -2.25, pos_c: 0.5, uncertainty: 0.125 });
  });

  it("decodes IMU offsets", () => {
    const p = new Uint8Array(108);
    const dv = new DataView(p.buffer);
    dv.setFloat32(20, 0.1, true);
    dv.setFloat32(48, 1, true);
    dv.setFloat32(52, 0.25, true);
    dv.setInt16(106, 2550, true);
    const i = decodeImu(p)!;
    expect(i.accel[0]).toBeCloseTo(0.1);
    expect(i.quat).toEqual([1, 0.25, 0, 0]);
    expect(i.temperature).toBeCloseTo(25.5);
    expect(decodeImu(new Uint8Array(50))).toBeUndefined();
  });
});
