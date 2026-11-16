import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { TelloSession } from "../src/session";
import { FakeTransport } from "./fake-transport";
import { CMD, STATE, flush, makeHelpers } from "./session-helpers";

let t: FakeTransport;

let s: TelloSession;

beforeEach(() => {
  vi.useFakeTimers();
  t = new FakeTransport();
  s = new TelloSession(t);
});

afterEach(async () => {
  await s.close();
  vi.useRealTimers();
});

// shared helpers bound to this file's transport and session
const { cmdTexts, rcCount, st, feed, toSdk, toFlying } = makeHelpers(() => t, () => s);

describe("TelloSession stuck takeoff and stick re-arming (part 1)", () => {
  it("R1: takeoff stuck without ok for 8 s with h>0 is flying and confirmed by state, rc flows, nothing else sent before", async () => {
    await toSdk();
    const tk = s.takeoff();
    await feed(7000, 0);
    await feed(800, 50);
    expect(s.basePhase).toBe("takingoff");
    await feed(300, 50);
    // The state shows it took off, so the takeoff counts as done (the real Tello replied after 8.7 s on
    // 2026-11-16, with video on), not cancelled.
    await expect(tk).resolves.toEqual({ ok: true, reply: "confirmed by state" });
    expect(s.basePhase).toBe("flying");
    expect(cmdTexts()).toEqual(["command", "takeoff"]);
    expect(s.stickArmEpoch).toBeGreaterThan(0);
    const n = rcCount();
    await feed(200, 50);
    expect(rcCount()).toBeGreaterThan(n);
  });

  it("R1: stuck takeoff with a land requested sends the deferred land at once", async () => {
    await toSdk();
    const tk = s.takeoff();
    await feed(100, 50);
    const ln = s.land();
    await feed(7900, 50);
    expect(cmdTexts()).toEqual(["command", "takeoff"]);
    await feed(300, 50);
    await tk;
    expect(cmdTexts().at(-1)).toBe("land");
    expect(s.basePhase).toBe("landing");
    t.emit(CMD, "ok");
    await expect(ln).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
  });

  it("R1: stuck takeoff with h=0 stays takingoff", async () => {
    await toSdk();
    void s.takeoff();
    await feed(12000, 0);
    expect(s.basePhase).toBe("takingoff");
    expect(rcCount()).toBe(0);
  });
});

describe("TelloSession stuck takeoff and stick re-arming (part 2)", () => {
  it("R1: stuck takeoff with a lost link does not unstick", async () => {
    await toSdk();
    void s.takeoff();
    st(50);
    await vi.advanceTimersByTimeAsync(9000);
    expect(s.link).toBe("lost");
    expect(s.basePhase).toBe("takingoff");
  });

  it("R7: takeoff timeout with h unknown (state without h, link lost by then) is flying and starts rc", async () => {
    await toSdk();
    t.emit(STATE, "bat:87;");
    const tk = s.takeoff();
    await vi.advanceTimersByTimeAsync(100);
    await vi.advanceTimersByTimeAsync(20000);
    await expect(tk).resolves.toMatchObject({ ok: false, reason: "timeout" });
    expect(s.basePhase).toBe("flying");
    expect(rcCount()).toBeGreaterThan(0);
  });

  it("R7: takeoff timeout with a lost link and h=0 is flying", async () => {
    await toSdk();
    st(0);
    const tk = s.takeoff();
    await vi.advanceTimersByTimeAsync(100);
    await vi.advanceTimersByTimeAsync(20000);
    await tk;
    expect(s.link).toBe("lost");
    expect(s.basePhase).toBe("flying");
  });
});

describe("TelloSession stuck takeoff and stick re-arming (part 3)", () => {
  it("R8: a failed emergency during a deferred land keeps the land and bumps stickArmEpoch", async () => {
    await toSdk();
    st(50);
    const tk = s.takeoff();
    await vi.advanceTimersByTimeAsync(100);
    const ln = s.land();
    const before = s.stickArmEpoch;
    const em = s.emergency();
    await flush();
    t.emit(CMD, "error");
    await expect(em).resolves.toMatchObject({ ok: false, reason: "error" });
    await tk;
    await flush();
    expect(cmdTexts().at(-1)).toBe("land");
    expect(s.basePhase).toBe("landing");
    expect(s.stickArmEpoch).toBeGreaterThan(before);
    t.emit(CMD, "ok");
    await flush();
    expect(s.basePhase).toBe("sdk");
    await ln;
  });

  it("R8: a failed emergency while flying bumps stickArmEpoch", async () => {
    await toFlying();
    const before = s.stickArmEpoch;
    const em = s.emergency();
    await flush();
    t.emit(CMD, "error");
    await em;
    expect(s.stickArmEpoch).toBeGreaterThan(before);
  });
});
