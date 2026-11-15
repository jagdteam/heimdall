import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { TelloSession } from "../src/session";
import * as c from "../src/commands";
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
const { rcCount, st, toSdk, toFlying } = makeHelpers(() => t, () => s);

describe("TelloSession motor stop detection motor stop detection (part 1)", () => {
  const stepStates = async (n: number, time: (i: number) => number, every = 100) => {
    for (let i = 0; i < n; i++) {
      t.emit(STATE, `h:50;bat:87;time:${time(i)};`);
      await vi.advanceTimersByTimeAsync(every);
    }
  };

  let stopped: string[];

  beforeEach(() => {
    stopped = [];
    s.on("motorsStopped", (e) => stopped.push(e.reason));
  });

  it("motor stop in flying goes to sdk, stops rc and reports crash", async () => {
    await toFlying();
    await stepStates(10, () => 7);
    expect(s.basePhase).toBe("flying");
    await stepStates(20, () => 7);
    expect(s.basePhase).toBe("sdk");
    expect(stopped).toEqual(["crash"]);
    await flush();
    const n = rcCount();
    await vi.advanceTimersByTimeAsync(300);
    expect(rcCount()).toBe(n);
  });

  it("a move in flight is cancelled by a crash", async () => {
    await toFlying();
    const mv = s.run(c.forward(20));
    await flush();
    await stepStates(30, () => 7);
    await expect(mv).resolves.toMatchObject({ ok: false, reason: "cancelled" });
    expect(s.basePhase).toBe("sdk");
    expect(stopped).toEqual(["crash"]);
  });
});

describe("TelloSession motor stop detection motor stop detection (part 2)", () => {
  const stepStates = async (n: number, time: (i: number) => number, every = 100) => {
    for (let i = 0; i < n; i++) {
      t.emit(STATE, `h:50;bat:87;time:${time(i)};`);
      await vi.advanceTimersByTimeAsync(every);
    }
  };

  let stopped: string[];

  beforeEach(() => {
    stopped = [];
    s.on("motorsStopped", (e) => stopped.push(e.reason));
  });

  it("does not trigger while time counts up each second, even with a 900 ms packet gap", async () => {
    await toFlying();
    await stepStates(30, (i) => Math.floor(i / 10));
    await vi.advanceTimersByTimeAsync(900); // packet gap
    await stepStates(40, (i) => 3 + Math.floor(i / 10));
    expect(s.basePhase).toBe("flying");
    expect(stopped).toEqual([]);
  });

  it("does not trigger with fewer than 15 state packets in the window", async () => {
    await toFlying();
    await stepStates(12, () => 7, 250); // 3 s, 12 packets
    expect(s.basePhase).toBe("flying");
    expect(stopped).toEqual([]);
  });

  it("does not trigger during takingoff", async () => {
    await toSdk();
    st(0);
    void s.takeoff();
    await flush();
    await stepStates(50, () => 0);
    expect(s.basePhase).toBe("takingoff");
    expect(stopped).toEqual([]);
  });
});

describe("TelloSession motor stop detection motor stop detection (part 3)", () => {
  const stepStates = async (n: number, time: (i: number) => number, every = 100) => {
    for (let i = 0; i < n; i++) {
      t.emit(STATE, `h:50;bat:87;time:${time(i)};`);
      await vi.advanceTimersByTimeAsync(every);
    }
  };

  let stopped: string[];

  beforeEach(() => {
    stopped = [];
    s.on("motorsStopped", (e) => stopped.push(e.reason));
  });

  it("an emergency with no reply followed by a motor stop counts as success", async () => {
    await toFlying();
    await stepStates(5, (i) => i);
    const em = s.emergency();
    await flush();
    await stepStates(40, () => 4);
    await expect(em).resolves.toEqual({ ok: true, reply: "confirmed by state" });
    expect(s.basePhase).toBe("sdk");
    expect(stopped).toEqual(["emergency"]);
  });

  it("a land with no reply followed by a motor stop is a landing: ok by state, reason landed", async () => {
    await toFlying();
    const ln = s.land();
    await flush();
    await stepStates(40, () => 7);
    await expect(ln).resolves.toEqual({ ok: true, reply: "confirmed by state" });
    expect(s.basePhase).toBe("sdk");
    expect(stopped).toEqual(["landed"]);
  });
});

describe("TelloSession motor stop detection motor stop detection (part 4)", () => {
  const stepStates = async (n: number, time: (i: number) => number, every = 100) => {
    for (let i = 0; i < n; i++) {
      t.emit(STATE, `h:50;bat:87;time:${time(i)};`);
      await vi.advanceTimersByTimeAsync(every);
    }
  };

  let stopped: string[];

  beforeEach(() => {
    stopped = [];
    s.on("motorsStopped", (e) => stopped.push(e.reason));
  });

  it("a land that replies ok in time leaves no motors-stopped event afterwards", async () => {
    await toFlying();
    const ln = s.land();
    await stepStates(5, () => 7);
    t.emit(CMD, "ok");
    await expect(ln).resolves.toMatchObject({ ok: true, reply: "ok" });
    expect(s.basePhase).toBe("sdk");
    await stepStates(50, () => 7);
    expect(stopped).toEqual([]);
  });

  it("an emergency with no reply and no motor stop is still a failure", async () => {
    await toFlying();
    const em = s.emergency();
    await flush();
    await stepStates(80, (i) => Math.floor(i / 10));
    await expect(em).resolves.toMatchObject({ ok: false, reason: "timeout" });
    expect(s.basePhase).toBe("flying");
    expect(stopped).toEqual([]);
  });
});
