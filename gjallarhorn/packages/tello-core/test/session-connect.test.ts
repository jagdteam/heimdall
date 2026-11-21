import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { TelloSession, type Phase } from "../src/session";
import * as c from "../src/commands";
import { FakeTransport } from "./fake-transport";
import { CMD, flush, makeHelpers } from "./session-helpers";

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
const { cmdTexts, st, answer, toSdk, invalid } = makeHelpers(() => t, () => s);

describe("TelloSession connect, video and command guards (part 1)", () => {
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
});

describe("TelloSession connect, video and command guards (part 2)", () => {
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
});

describe("TelloSession connect, video and command guards (part 3)", () => {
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
});
