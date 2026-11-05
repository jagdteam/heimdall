import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { TelloSession, type Phase } from "../src/session";
import * as c from "../src/commands";
import { FakeTransport } from "./fake-transport";

const CMD = 8889;
const STATE = 8890;
const flush = () => vi.advanceTimersByTimeAsync(0);

describe("TelloSession", () => {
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

  const cmdTexts = () => t.sent.filter((d) => !d.text.startsWith("rc ")).map((d) => d.text);
  const rcCount = () => t.sent.filter((d) => d.text.startsWith("rc ")).length;
  const st = (h: number) => t.emit(STATE, `h:${h};bat:87;`);
  /** Wait out the command gap, then deliver a reply. */
  const answer = async (text: string) => {
    await vi.advanceTimersByTimeAsync(100);
    t.emit(CMD, text);
  };
  const toSdk = async () => {
    const p = s.connect();
    await flush();
    st(0);
    t.emit(CMD, "ok");
    await p;
  };
  const toFlying = async (h = 50) => {
    await toSdk();
    st(h);
    const p = s.takeoff();
    await answer("ok");
    await p;
  };
  const invalid = (phase: string) => ({ ok: false, reason: "error", reply: `invalid phase: ${phase}` });

  it("connects: idle > connecting > sdk", async () => {
    const p = s.connect();
    expect(s.phase).toBe("connecting");
    await flush();
    expect(cmdTexts()).toEqual(["command"]);
    st(0); // the link counts as lost until the first state packet
    t.emit(CMD, "ok");
    await expect(p).resolves.toEqual({ ok: true, reply: "ok" });
    expect(s.phase).toBe("sdk");
    expect(s.basePhase).toBe("sdk");
    expect(phases).toEqual(["connecting", "sdk"]);
  });

  it("connect failure returns to idle and can be retried", async () => {
    const p = s.connect();
    await flush();
    t.emit(CMD, "error");
    await expect(p).resolves.toMatchObject({ ok: false, reason: "error" });
    expect(s.phase).toBe("idle");
    await vi.advanceTimersByTimeAsync(100);
    const p2 = s.connect();
    await flush();
    st(0);
    t.emit(CMD, "ok");
    await p2;
    expect(s.phase).toBe("sdk");
  });

  it("calls in a phase that does not allow them send nothing", async () => {
    for (const call of [
      () => s.takeoff(),
      () => s.land(),
      () => s.emergency(),
      () => s.startVideo(),
      () => s.stopVideo(),
      () => s.run(c.forward(30)),
    ]) {
      await expect(call()).resolves.toEqual(invalid("idle"));
    }
    expect(t.sent).toHaveLength(0);
    await toSdk();
    const before = t.sent.length;
    await expect(s.connect()).resolves.toEqual(invalid("sdk"));
    await expect(s.run(c.forward(30))).resolves.toEqual(invalid("sdk"));
    expect(t.sent).toHaveLength(before);
  });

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
    await vi.advanceTimersByTimeAsync(100);
    await vi.advanceTimersByTimeAsync(20000);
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

  it("land during takeoff that fails with h>0 is flying and rc frames flow", async () => {
    await toSdk();
    st(50);
    const tk = s.takeoff();
    await vi.advanceTimersByTimeAsync(100);
    const ln = s.land();
    await expect(tk).resolves.toEqual({ ok: false, reason: "cancelled" });
    await flush();
    t.emit(CMD, "error");
    await ln;
    expect(s.basePhase).toBe("flying");
    const n = rcCount();
    await vi.advanceTimersByTimeAsync(100);
    expect(rcCount()).toBe(n + 2);
  });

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
    await vi.advanceTimersByTimeAsync(100);
    await vi.advanceTimersByTimeAsync(20000);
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

  it("takeoff is refused while the link is lost and sends nothing", async () => {
    await toSdk();
    await vi.advanceTimersByTimeAsync(2500);
    expect(s.link).toBe("lost");
    const before = t.sent.length;
    await expect(s.takeoff()).resolves.toEqual({ ok: false, reason: "error", reply: "link lost" });
    expect(t.sent).toHaveLength(before);
    expect(s.basePhase).toBe("sdk");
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

  it("startVideo and stopVideo flip the video flag", async () => {
    await toSdk();
    expect(s.videoOn).toBe(false);
    const a = s.startVideo();
    await vi.advanceTimersByTimeAsync(100);
    t.emit(CMD, "ok");
    await a;
    expect(s.videoOn).toBe(true);
    const b = s.stopVideo();
    await vi.advanceTimersByTimeAsync(100);
    t.emit(CMD, "ok");
    await b;
    expect(s.videoOn).toBe(false);
    expect(cmdTexts()).toEqual(["command", "streamon", "streamoff"]);
  });

  it("failed startVideo leaves the flag off", async () => {
    await toSdk();
    const a = s.startVideo();
    await vi.advanceTimersByTimeAsync(100);
    t.emit(CMD, "error");
    await a;
    expect(s.videoOn).toBe(false);
  });

  it("run() guards", async () => {
    await toSdk();
    await expect(s.run(c.rc(0, 0, 0, 0))).resolves.toEqual({
      ok: false, reason: "error", reply: "use setSticks for rc",
    });
    await expect(s.run(c.land())).resolves.toEqual({
      ok: false, reason: "error", reply: "use land() or emergency()",
    });
    await expect(s.run(c.emergency())).resolves.toEqual({
      ok: false, reason: "error", reply: "use land() or emergency()",
    });
    await expect(s.run(c.forward(30))).resolves.toEqual(invalid("sdk"));
    const sp = s.run(c.setSpeed(50));
    await vi.advanceTimersByTimeAsync(100);
    t.emit(CMD, "ok");
    await expect(sp).resolves.toMatchObject({ ok: true });
    const rd = s.run(c.read("battery?"));
    await vi.advanceTimersByTimeAsync(100);
    t.emit(CMD, "87");
    await expect(rd).resolves.toEqual({ ok: true, reply: "87" });
    expect(cmdTexts()).toEqual(["command", "speed 50", "battery?"]);

    const tk = s.takeoff();
    await answer("ok");
    await tk;
    const fw = s.run(c.forward(30));
    await vi.advanceTimersByTimeAsync(100);
    expect(cmdTexts().at(-1)).toBe("forward 30");
    t.emit(CMD, "ok");
    await expect(fw).resolves.toMatchObject({ ok: true });
  });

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
