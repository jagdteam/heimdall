import { describe, it, expect } from "vitest";
import { parseState } from "../src/state";

const PKT =
  "pitch:0;roll:0;yaw:0;vgx:0;vgy:0;vgz:0;templ:83;temph:85;tof:10;h:0;bat:87;baro:-60.08;time:0;agx:-5.00;agy:0.00;agz:-998.00;\r\n";

describe("parseState", () => {
  it("parses a real packet", () => {
    const s = parseState(PKT);
    expect(s).toMatchObject({ pitch: 0, templ: 83, temph: 85, tof: 10, h: 0, bat: 87, baro: -60.08, agx: -5, agz: -998 });
    expect(s.extra).toEqual({});
  });
  it("parses bytes", () => {
    const bytes = Uint8Array.from(PKT, (ch) => ch.charCodeAt(0));
    expect(parseState(bytes).bat).toBe(87);
  });
  it("handles a truncated packet", () => {
    const s = parseState("pitch:0;roll:0;yaw:0;vgx:0;vg");
    expect(s.yaw).toBe(0);
    expect(s.vgx).toBe(0);
    expect(s.vgy).toBeUndefined();
    expect(s.extra).toEqual({});
  });
  it("survives garbage", () => {
    const s = parseState(new Uint8Array([0xcc, 0xff, 0x00, 0x3a, 0x3b, 0x3a, 0x01]));
    expect(s.extra).toEqual({});
    expect(parseState("").extra).toEqual({});
  });
  it("keeps unknown keys in extra", () => {
    const s = parseState("bat:50; foo : bar baz ;x:1:2;");
    expect(s.bat).toBe(50);
    expect(s.extra).toEqual({ foo: "bar baz", x: "1:2" });
  });
  it("skips non-numeric known values", () => {
    const s = parseState("bat:abc;h:5");
    expect(s.bat).toBeUndefined();
    expect(s.h).toBe(5);
    expect(s.extra).toEqual({});
  });
});
