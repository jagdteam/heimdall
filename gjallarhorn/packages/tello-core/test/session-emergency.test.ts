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
const { cmdTexts, rcCount, toSdk, toFlying } = makeHelpers(() => t, () => s);

describe("TelloSession emergency (part 1)", () => {
  it("emergency during takeoff cancels it, goes to sdk and leaves rc stopped", async () => {
    await toSdk();
    const tk = s.takeoff();
    await vi.advanceTimersByTimeAsync(100);
    expect(cmdTexts().at(-1)).toBe("takeoff");
    const em = s.emergency();
    await expect(tk).resolves.toEqual({ ok: false, reason: "cancelled" });
    expect(s.basePhase).toBe("takingoff");
    await flush();
    expect(cmdTexts().at(-1)).toBe("emergency");
    t.emit(CMD, "ok");
    await expect(em).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
    await vi.advanceTimersByTimeAsync(300);
    expect(rcCount()).toBe(0);
  });

  it("emergency while flying goes to sdk and stops rc on success", async () => {
    await toFlying();
    const em = s.emergency();
    await flush();
    t.emit(CMD, "ok");
    await em;
    expect(s.basePhase).toBe("sdk");
    await flush();
    const n = rcCount();
    await vi.advanceTimersByTimeAsync(300);
    expect(rcCount()).toBe(n);
  });
});

describe("TelloSession emergency (part 2)", () => {
  it("emergency that fails while flying stays flying with rc running, land still allowed", async () => {
    await toFlying();
    const em = s.emergency();
    await flush();
    t.emit(CMD, "error");
    await expect(em).resolves.toMatchObject({ ok: false, reason: "error" });
    expect(s.basePhase).toBe("flying");
    const n = rcCount();
    await vi.advanceTimersByTimeAsync(100);
    expect(rcCount()).toBe(n + 2);
    const ln = s.land();
    await flush();
    expect(cmdTexts().at(-1)).toBe("land");
    t.emit(CMD, "ok");
    await expect(ln).resolves.toMatchObject({ ok: true });
  });

  it("emergency that times out while flying is flying again with rc running", async () => {
    await toFlying();
    const em = s.emergency();
    await vi.advanceTimersByTimeAsync(100);
    await vi.advanceTimersByTimeAsync(8000);
    await expect(em).resolves.toMatchObject({ ok: false, reason: "timeout" });
    expect(s.basePhase).toBe("flying");
    const n = rcCount();
    await vi.advanceTimersByTimeAsync(100);
    expect(rcCount()).toBeGreaterThan(n);
    const ln = s.land();
    await flush();
    expect(cmdTexts().at(-1)).toBe("land");
    t.emit(CMD, "ok");
    await ln;
  });
});

describe("TelloSession emergency (part 3)", () => {
  it("emergency stops rc at call time, before any reply", async () => {
    await toFlying();
    void s.emergency();
    await flush();
    const n = rcCount();
    await vi.advanceTimersByTimeAsync(300);
    expect(rcCount()).toBe(n);
    t.emit(CMD, "ok");
    await flush();
  });

  it("emergency while land is in flight is sent at once, land is cancelled, phase sdk, rc stopped", async () => {
    await toFlying();
    const ln = s.land();
    await flush();
    expect(cmdTexts().at(-1)).toBe("land");
    const em = s.emergency();
    await expect(ln).resolves.toEqual({ ok: false, reason: "cancelled" });
    await flush();
    expect(cmdTexts().at(-1)).toBe("emergency");
    t.emit(CMD, "ok");
    await expect(em).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
    await flush();
    const n = rcCount();
    await vi.advanceTimersByTimeAsync(300);
    expect(rcCount()).toBe(n);
  });
});

describe("TelloSession emergency (part 4)", () => {
  it("emergency during a deferred land is sent at once, no land follows, land resolves cancelled", async () => {
    await toSdk();
    const tk = s.takeoff();
    await vi.advanceTimersByTimeAsync(100);
    const ln = s.land();
    const em = s.emergency();
    await expect(ln).resolves.toEqual({ ok: false, reason: "cancelled" });
    expect(s.landPending).toBe(false);
    await expect(tk).resolves.toEqual({ ok: false, reason: "cancelled" });
    await flush();
    expect(cmdTexts().at(-1)).toBe("emergency");
    t.emit(CMD, "ok");
    await expect(em).resolves.toMatchObject({ ok: true });
    await vi.advanceTimersByTimeAsync(1000);
    expect(cmdTexts()).not.toContain("land");
  });
});
