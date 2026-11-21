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
const { cmdTexts, rcCount, st, toSdk, toFlying, invalid } = makeHelpers(() => t, () => s);

describe("TelloSession deferred land and retry (part 1)", () => {
  it("land during takeoff is deferred: nothing sent until takeoff ok, then exactly one land", async () => {
    await toSdk();
    const tk = s.takeoff();
    await vi.advanceTimersByTimeAsync(100);
    const ln = s.land();
    expect(s.landPending).toBe(true);
    expect(s.basePhase).toBe("takingoff");
    await vi.advanceTimersByTimeAsync(3000);
    expect(cmdTexts()).toEqual(["command", "takeoff"]);
    t.emit(CMD, "ok");
    await expect(tk).resolves.toMatchObject({ ok: true });
    await flush();
    expect(s.landPending).toBe(false);
    expect(s.basePhase).toBe("landing");
    expect(cmdTexts()).toEqual(["command", "takeoff", "land"]);
    t.emit(CMD, "ok");
    await expect(ln).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
    expect(cmdTexts().filter((x) => x === "land")).toHaveLength(1);
  });

  it("a second land during takeoff returns the same deferred land", async () => {
    await toSdk();
    void s.takeoff();
    await vi.advanceTimersByTimeAsync(100);
    const a = s.land();
    const b = s.land();
    t.emit(CMD, "ok");
    await flush();
    t.emit(CMD, "ok");
    await expect(a).resolves.toMatchObject({ ok: true });
    await expect(b).resolves.toMatchObject({ ok: true });
    expect(cmdTexts().filter((x) => x === "land")).toHaveLength(1);
  });
});

describe("TelloSession deferred land and retry (part 2)", () => {
  it("takeoff timeout with land requested still sends land", async () => {
    await toSdk();
    st(50);
    const tk = s.takeoff();
    await vi.advanceTimersByTimeAsync(100);
    const ln = s.land();
    await vi.advanceTimersByTimeAsync(20000);
    await expect(tk).resolves.toMatchObject({ ok: false, reason: "timeout" });
    expect(cmdTexts().at(-1)).toBe("land");
    t.emit(CMD, "ok");
    await expect(ln).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
  });

  it("land requested during takeoff that errors with h>0: land error leaves flying and rc frames flow", async () => {
    await toSdk();
    st(50);
    const tk = s.takeoff();
    await vi.advanceTimersByTimeAsync(100);
    const ln = s.land();
    t.emit(CMD, "error");
    await tk;
    await vi.advanceTimersByTimeAsync(100);
    expect(cmdTexts().at(-1)).toBe("land");
    t.emit(CMD, "error");
    await ln;
    expect(s.basePhase).toBe("flying");
    const n = rcCount();
    await vi.advanceTimersByTimeAsync(100);
    expect(rcCount()).toBe(n + 2);
  });
});

describe("TelloSession deferred land and retry (part 3)", () => {
  it("retryLand is refused before landRetryAfterMs, allowed after, and cancels the first land", async () => {
    await toFlying();
    const first = s.land();
    await flush();
    expect(s.landWaitingMs).toBe(0);
    await vi.advanceTimersByTimeAsync(3900);
    expect(s.landWaitingMs).toBe(3900);
    await expect(s.retryLand()).resolves.toMatchObject({ ok: false, reason: "error" });
    expect(cmdTexts().filter((x) => x === "land")).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(100);
    const second = s.retryLand();
    await expect(first).resolves.toEqual({ ok: false, reason: "cancelled" });
    await flush();
    expect(cmdTexts().filter((x) => x === "land")).toHaveLength(2);
    expect(s.basePhase).toBe("landing");
    expect(s.landWaitingMs).toBe(0);
    t.emit(CMD, "ok");
    await expect(second).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
    expect(s.landWaitingMs).toBeNull();
  });

  it("retryLand outside landing is refused", async () => {
    await toFlying();
    await expect(s.retryLand()).resolves.toEqual(invalid("flying"));
  });
});
