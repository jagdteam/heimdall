import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { TelloSession, type Phase } from "../src/session";
import * as c from "../src/commands";
import { FakeTransport } from "./fake-transport";
import { CMD, STATE, flush, makeHelpers } from "./session-helpers";

let t: FakeTransport;

let s: TelloSession;

let phases: Phase[];

beforeEach(() => {
  vi.useFakeTimers();
  t = new FakeTransport();
  s = new TelloSession(t);
  phases = [];
  s.on("phase", (p) => phases.push(p));
});

afterEach(async () => {
  await s.close();
  vi.useRealTimers();
});

// shared helpers bound to this file's transport and session
const { cmdTexts, st, toSdk, toFlying, toFlyingFromSdk } = makeHelpers(() => t, () => s);

describe("TelloSession events, link, keepalive and close (part 1)", () => {
  it("a throwing phase listener does not stop land from being sent", async () => {
    await toFlying();
    s.on("phase", () => {
      throw new Error("boom");
    });
    const ln = s.land();
    await flush();
    expect(cmdTexts().at(-1)).toBe("land");
    t.emit(CMD, "ok");
    await expect(ln).resolves.toMatchObject({ ok: true });
  });

  it("a throwing link listener does not stop rc going neutral on link loss", async () => {
    await toFlying();
    s.on("link", () => {
      throw new Error("boom");
    });
    const sticks = { lr: 30, fb: 0, ud: 0, yaw: 0 };
    for (let i = 0; i < 25; i++) {
      await vi.advanceTimersByTimeAsync(100);
      s.setSticks(sticks);
    }
    expect(s.link).toBe("lost");
    await vi.advanceTimersByTimeAsync(50);
    expect(t.sent.at(-1)?.text).toBe("rc 0 0 0 0");
  });

  it("close is idempotent", async () => {
    await toSdk();
    const spy = vi.spyOn(t, "close");
    await s.close();
    await s.close();
    expect(spy).toHaveBeenCalledTimes(1);
  });

  it("a rejecting transport.close still ends in idle", async () => {
    await toSdk();
    vi.spyOn(t, "close").mockRejectedValue(new Error("close failed"));
    await expect(s.close()).rejects.toThrow("close failed");
    expect(s.basePhase).toBe("idle");
  });
});

describe("TelloSession events, link, keepalive and close (part 2)", () => {
  it("keepalive sends battery? after 5 s idle", async () => {
    await toSdk();
    await vi.advanceTimersByTimeAsync(4999);
    expect(cmdTexts()).toEqual(["command"]);
    await vi.advanceTimersByTimeAsync(1);
    expect(cmdTexts()).toEqual(["command", "battery?"]);
    t.emit(CMD, "87");
    await flush();
  });

  it("keepalive stays quiet while commands flow", async () => {
    await toSdk();
    await vi.advanceTimersByTimeAsync(4000);
    const rd = s.run(c.read("time?"));
    await vi.advanceTimersByTimeAsync(100);
    t.emit(CMD, "5");
    await rd;
    await vi.advanceTimersByTimeAsync(900);
    expect(cmdTexts()).toEqual(["command", "time?"]);
    await vi.advanceTimersByTimeAsync(5000);
    expect(cmdTexts().at(-1)).toBe("battery?");
  });

  it("emits state events and feeds the link monitor", () => {
    const states: unknown[] = [];
    const links: string[] = [];
    s.on("state", (v) => states.push(v));
    s.on("link", (v) => links.push(v));
    expect(s.state).toBeNull();
    expect(s.link).toBe("lost");
    st(12);
    expect(s.state?.h).toBe(12);
    expect(s.state?.bat).toBe(87);
    expect(states).toHaveLength(1);
    expect(s.link).toBe("ok");
    expect(links).toEqual(["ok"]);
  });
});

describe("TelloSession events, link, keepalive and close (part 3)", () => {
  it("on() returns an unsubscribe function", () => {
    const seen: unknown[] = [];
    const off = s.on("state", (v) => seen.push(v));
    st(1);
    off();
    st(2);
    expect(seen).toHaveLength(1);
  });

  it("shows lost after 2 s without state, rc goes neutral, and recovers", async () => {
    await toFlying();
    const sticks = { lr: 30, fb: 0, ud: 0, yaw: 0 };
    s.setSticks(sticks);
    await vi.advanceTimersByTimeAsync(50);
    expect(s.phase).toBe("flying");
    expect(t.sent.at(-1)?.text).toBe("rc 30 0 0 0");
    // keep the sticks fresh, but send no state for 2 s
    for (let i = 0; i < 20; i++) {
      await vi.advanceTimersByTimeAsync(100);
      s.setSticks(sticks);
    }
    expect(s.link).toBe("lost");
    expect(s.phase).toBe("lost");
    expect(s.basePhase).toBe("flying");
    expect(phases.at(-1)).toBe("lost");
    await vi.advanceTimersByTimeAsync(50);
    expect(t.sent.at(-1)?.text).toBe("rc 0 0 0 0");
    st(50);
    expect(s.phase).toBe("flying");
    expect(phases.at(-1)).toBe("flying");
    await vi.advanceTimersByTimeAsync(50);
    expect(t.sent.at(-1)?.text).toBe("rc 30 0 0 0");
  });

  it("emits phase only when the shown phase changes", async () => {
    await toFlying();
    expect(phases).toEqual(["connecting", "sdk", "takingoff", "flying"]);
  });
});

describe("TelloSession events, link, keepalive and close (part 4)", () => {
  it("land works while the shown phase is lost", async () => {
    await toFlying();
    await vi.advanceTimersByTimeAsync(2500);
    expect(s.phase).toBe("lost");
    const p = s.land();
    await flush();
    expect(cmdTexts().at(-1)).toBe("land");
    t.emit(CMD, "ok");
    await expect(p).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
  });

  /** Keep the link fresh with state packets (h) every 100 ms for ms. */

  it("R11: setSticks is ignored outside flying", async () => {
    await toSdk();
    s.setSticks({ lr: 40, fb: 0, ud: 0, yaw: 0 });
    await toFlyingFromSdk();
    await vi.advanceTimersByTimeAsync(50);
    expect(t.sent.some((d) => d.text === "rc 40 0 0 0")).toBe(false);
  });

  it("setSticks is forwarded to the rc loop", async () => {
    await toFlying();
    s.setSticks({ lr: 40, fb: -10, ud: 0, yaw: 5 });
    await vi.advanceTimersByTimeAsync(50);
    expect(t.sent.at(-1)?.text).toBe("rc 40 -10 0 5");
  });

  it("close stops everything and closes the transport", async () => {
    await toFlying();
    await s.close();
    expect(t.closed).toBe(true);
    expect(s.basePhase).toBe("idle");
    expect(s.phase).toBe("idle");
    await flush();
    const n = t.sent.length;
    await vi.advanceTimersByTimeAsync(10000);
    expect(t.sent.length).toBe(n);
    expect(t.subscriberCount(STATE)).toBe(0);
  });
});
