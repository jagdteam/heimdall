import { describe, it, expect } from "vitest";
import * as c from "../src/commands";
import { TELLO_DEFAULTS as D } from "../src/defaults";

describe("command builders", () => {
  it("builds control commands", () => {
    expect(c.command()).toMatchObject({ text: "command", kind: "control", priority: false, timeoutMs: D.commandTimeoutMs, expectsReply: true });
    expect(c.streamon().text).toBe("streamon");
    expect(c.streamoff().text).toBe("streamoff");
  });
  it("builds flight commands", () => {
    expect(c.takeoff()).toMatchObject({ text: "takeoff", kind: "flight", priority: false, timeoutMs: D.takeoffLandTimeoutMs });
    expect(c.land()).toMatchObject({ text: "land", priority: true, timeoutMs: D.takeoffLandTimeoutMs });
    expect(c.emergency()).toMatchObject({ text: "emergency", priority: true, timeoutMs: D.commandTimeoutMs });
  });
  it("builds moves and turns", () => {
    expect(c.up(50).text).toBe("up 50");
    expect(c.down(20).text).toBe("down 20");
    expect(c.left(500).text).toBe("left 500");
    expect(c.right(30).text).toBe("right 30");
    expect(c.forward(30).text).toBe("forward 30");
    expect(c.back(30)).toMatchObject({ text: "back 30", kind: "flight", timeoutMs: D.takeoffLandTimeoutMs });
    expect(c.cw(90).text).toBe("cw 90");
    expect(c.ccw(3600).text).toBe("ccw 3600");
    expect(c.flip("l")).toMatchObject({ text: "flip l", kind: "flight" });
  });
  it("builds speed and reads", () => {
    expect(c.setSpeed(50)).toMatchObject({ text: "speed 50", kind: "control", timeoutMs: D.commandTimeoutMs });
    expect(c.read("battery?")).toMatchObject({ text: "battery?", kind: "read", timeoutMs: D.commandTimeoutMs });
  });
  it("throws RangeError naming command and range", () => {
    expect(() => c.up(19)).toThrow(RangeError);
    expect(() => c.up(19)).toThrow("up: cm must be an integer 20..500");
    expect(() => c.forward(501)).toThrow(RangeError);
    expect(() => c.left(30.5)).toThrow(RangeError);
    expect(() => c.cw(0)).toThrow("cw: deg must be an integer 1..3600");
    expect(() => c.ccw(3601)).toThrow(RangeError);
    expect(() => c.setSpeed(9)).toThrow("speed: cmPerS must be an integer 10..100");
    expect(() => c.setSpeed(NaN)).toThrow(RangeError);
  });
  it("rc rounds and clamps, never throws", () => {
    expect(c.rc(0, 0, 0, 0).text).toBe("rc 0 0 0 0");
    expect(c.rc(150, -150, 49.6, -0.4).text).toBe("rc 100 -100 50 0");
    expect(c.rc(0, 0, 0, 0)).toMatchObject({ kind: "flight", priority: false, timeoutMs: 0, expectsReply: false });
  });
  it("encodes and decodes", () => {
    expect(Array.from(c.encodeCommand(c.up(50)))).toEqual([117, 112, 32, 53, 48]);
    expect(c.decodeReply(new Uint8Array([0xcc, 0x6f, 0x6b, 0x0d, 0x0a]))).toBe("ok");
  });
});
