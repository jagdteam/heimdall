import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { TelloSession } from "../src/session";
import { FakeTransport } from "./fake-transport";
import { CMD, flush, makeHelpers } from "./session-helpers";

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
const { cmdTexts, rcCount, st, feed, answer, toSdk, toFlying } = makeHelpers(() => t, () => s);

describe("TelloSession takeoff and land (part 1)", () => {
  it("takeoff ok enters flying and starts the rc loop", async () => {
    await toSdk();
    const p = s.takeoff();
    expect(s.basePhase).toBe("takingoff");
    await answer("ok");
    await expect(p).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("flying");
    const n = rcCount();
    expect(n).toBeGreaterThanOrEqual(1);
    expect(t.sent.at(-1)).toEqual({ port: CMD, text: "rc 0 0 0 0" });
    await vi.advanceTimersByTimeAsync(150);
    expect(rcCount()).toBe(n + 3);
  });

  it("takeoff timeout with h>0 is flying", async () => {
    await toSdk();
    st(50);
    const p = s.takeoff();
    await vi.advanceTimersByTimeAsync(100);
    await vi.advanceTimersByTimeAsync(20000);
    await expect(p).resolves.toMatchObject({ ok: false, reason: "timeout" });
    expect(s.basePhase).toBe("flying");
    expect(rcCount()).toBeGreaterThan(0);
  });

  it("takeoff timeout with h=0 is sdk", async () => {
    await toSdk();
    st(0);
    const p = s.takeoff();
    await feed(20100, 0); // fresh state keeps showing h=0
    await expect(p).resolves.toMatchObject({ ok: false, reason: "timeout" });
    expect(s.basePhase).toBe("sdk");
    expect(rcCount()).toBe(0);
  });

  it("takeoff error returns to sdk", async () => {
    await toSdk();
    const p = s.takeoff();
    await answer("error");
    await p;
    expect(s.basePhase).toBe("sdk");
    expect(rcCount()).toBe(0);
  });
});

describe("TelloSession takeoff and land (part 2)", () => {
  it("land ok goes to sdk and stops rc with one neutral", async () => {
    await toFlying();
    s.setSticks({ lr: 20, fb: 0, ud: 0, yaw: 0 });
    await vi.advanceTimersByTimeAsync(100);
    const p = s.land();
    expect(s.basePhase).toBe("landing");
    await flush();
    t.emit(CMD, "ok");
    await expect(p).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
    await flush();
    const n = rcCount();
    expect(t.sent.at(-1)).toEqual({ port: CMD, text: "rc 0 0 0 0" });
    await vi.advanceTimersByTimeAsync(500);
    expect(rcCount()).toBe(n);
  });

  it("land error with h>0 stays flying and rc keeps running", async () => {
    await toFlying(50);
    const p = s.land();
    await flush();
    t.emit(CMD, "error");
    await p;
    expect(s.basePhase).toBe("flying");
    const n = rcCount();
    await vi.advanceTimersByTimeAsync(100);
    expect(rcCount()).toBe(n + 2);
  });

  it("land error with h<=0 goes to sdk and stops rc", async () => {
    await toFlying(50);
    st(0);
    const p = s.land();
    await flush();
    t.emit(CMD, "error");
    await p;
    expect(s.basePhase).toBe("sdk");
    await flush();
    const n = rcCount();
    await vi.advanceTimersByTimeAsync(300);
    expect(rcCount()).toBe(n);
  });
});

describe("TelloSession takeoff and land (part 3)", () => {
  it("land from sdk is allowed and stays sdk on ok", async () => {
    await toSdk();
    const ln = s.land();
    await flush();
    expect(cmdTexts().at(-1)).toBe("land");
    t.emit(CMD, "ok");
    await expect(ln).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
  });

  it("land is allowed from sdk after a takeoff that timed out with h=0", async () => {
    await toSdk();
    st(0);
    const p = s.takeoff();
    await feed(20100, 0);
    await p;
    expect(s.basePhase).toBe("sdk");
    const ln = s.land();
    await flush();
    expect(cmdTexts().at(-1)).toBe("land");
    t.emit(CMD, "ok");
    await ln;
    expect(s.basePhase).toBe("sdk");
  });

  it("land holds the rc loop at call time: the next tick is neutral", async () => {
    await toFlying();
    const sticks = { lr: 30, fb: 0, ud: 0, yaw: 0 };
    s.setSticks(sticks);
    await vi.advanceTimersByTimeAsync(50);
    expect(t.sent.at(-1)?.text).toBe("rc 30 0 0 0");
    void s.land();
    s.setSticks(sticks);
    await vi.advanceTimersByTimeAsync(50);
    expect(t.sent.at(-1)?.text).toBe("rc 0 0 0 0");
    t.emit(CMD, "ok");
    await flush();
  });
});

describe("TelloSession takeoff and land (part 4)", () => {
  it("takeoff is refused while the link is lost and sends nothing", async () => {
    await toSdk();
    await vi.advanceTimersByTimeAsync(2500);
    expect(s.link).toBe("lost");
    const before = t.sent.length;
    await expect(s.takeoff()).resolves.toEqual({ ok: false, reason: "error", reply: "link lost" });
    expect(t.sent).toHaveLength(before);
    expect(s.basePhase).toBe("sdk");
  });
});
