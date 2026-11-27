import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { RcLoop } from "../src/rc-loop";
import { FakeTransport } from "./fake-transport";

const PORT = 8889;

let t: FakeTransport;

let loop: RcLoop;

beforeEach(() => {
  vi.useFakeTimers();
  t = new FakeTransport();
  loop = new RcLoop(t);
});

afterEach(() => {
  loop.stop();
  vi.useRealTimers();
});

const texts = () => t.sent.map((s) => s.text);

describe("RcLoop (part 1)", () => {
  it("sends the first tick immediately, then every 50 ms", async () => {
    loop.start();
    expect(loop.running).toBe(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(t.sent).toEqual([{ port: PORT, text: "rc 0 0 0 0" }]);
    await vi.advanceTimersByTimeAsync(49);
    expect(t.sent).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(t.sent).toHaveLength(2);
    await vi.advanceTimersByTimeAsync(100);
    expect(t.sent).toHaveLength(4);
  });

  it("start is idempotent", async () => {
    loop.start();
    loop.start();
    await vi.advanceTimersByTimeAsync(0);
    expect(t.sent).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(50);
    expect(t.sent).toHaveLength(2);
  });

  it("passes stick values through, clamped by rc()", async () => {
    loop.setSticks({ lr: 10, fb: -20, ud: 30, yaw: 500 });
    loop.start();
    await vi.advanceTimersByTimeAsync(0);
    expect(texts()).toEqual(["rc 10 -20 30 100"]);
  });

  it("goes neutral after 250 ms without new input", async () => {
    loop.setSticks({ lr: 10, fb: 0, ud: 0, yaw: 0 });
    loop.start();
    await vi.advanceTimersByTimeAsync(250);
    expect(texts().at(-1)).toBe("rc 10 0 0 0");
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 0 0 0 0");
    loop.setSticks({ lr: 5, fb: 0, ud: 0, yaw: 0 });
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 5 0 0 0");
  });
});

describe("RcLoop (part 2)", () => {
  it("is neutral while the link is lost and resumes after", async () => {
    loop.start();
    loop.setSticks({ lr: 10, fb: 0, ud: 0, yaw: 0 });
    loop.setLinkLost(true);
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 0 0 0 0");
    loop.setSticks({ lr: 10, fb: 0, ud: 0, yaw: 0 });
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 0 0 0 0");
    loop.setLinkLost(false);
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 10 0 0 0");
  });

  it("stop sends one neutral and halts", async () => {
    loop.setSticks({ lr: 10, fb: 0, ud: 0, yaw: 0 });
    loop.start();
    await vi.advanceTimersByTimeAsync(0);
    const before = t.sent.length;
    loop.stop();
    expect(loop.running).toBe(false);
    await vi.advanceTimersByTimeAsync(0);
    expect(t.sent).toHaveLength(before + 1);
    expect(texts().at(-1)).toBe("rc 0 0 0 0");
    await vi.advanceTimersByTimeAsync(500);
    expect(t.sent).toHaveLength(before + 1);
  });

  it("stop when not running sends nothing", async () => {
    loop.stop();
    await vi.advanceTimersByTimeAsync(100);
    expect(t.sent).toHaveLength(0);
  });
});

describe("RcLoop (part 3)", () => {
  it("counts rejected sends and keeps looping", async () => {
    t.failNextSend();
    loop.start();
    await vi.advanceTimersByTimeAsync(0);
    expect(loop.sendErrors).toBe(1);
    expect(loop.running).toBe(true);
    await vi.advanceTimersByTimeAsync(50);
    expect(t.sent).toHaveLength(1);
    expect(loop.sendErrors).toBe(1);
  });

  it("hold sends neutral regardless of sticks until released", async () => {
    loop.start();
    loop.setSticks({ lr: 10, fb: 0, ud: 0, yaw: 0 });
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 10 0 0 0");
    loop.hold(true);
    loop.setSticks({ lr: 10, fb: 0, ud: 0, yaw: 0 });
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 0 0 0 0");
    loop.hold(false);
    loop.setSticks({ lr: 10, fb: 0, ud: 0, yaw: 0 });
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 10 0 0 0");
  });

  it("start does not change hold, stop clears it", async () => {
    loop.hold(true);
    loop.start();
    loop.setSticks({ lr: 10, fb: 0, ud: 0, yaw: 0 });
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 0 0 0 0");
    loop.stop();
    loop.start();
    loop.setSticks({ lr: 10, fb: 0, ud: 0, yaw: 0 });
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 10 0 0 0");
  });
});

describe("RcLoop (part 4)", () => {
  it("stop forgets the sticks: the first tick after a restart is neutral", async () => {
    loop.setSticks({ lr: 10, fb: 0, ud: 0, yaw: 0 });
    loop.start();
    await vi.advanceTimersByTimeAsync(0);
    loop.stop();
    const before = t.sent.length;
    loop.start();
    await vi.advanceTimersByTimeAsync(0);
    expect(t.sent[before]!.text).toBe("rc 0 0 0 0");
  });
});

describe("RcLoop assist", () => {
  const A = { lr: 4, fb: -3, ud: 0, yaw: 0 };

  it("sends fresh assist sticks when there is no pilot input", async () => {
    loop.start();
    loop.setAssist(A);
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 4 -3 0 0");
  });

  it("assist goes neutral once it is older than 500 ms", async () => {
    loop.start();
    loop.setAssist(A);
    await vi.advanceTimersByTimeAsync(500);
    expect(texts().at(-1)).toBe("rc 4 -3 0 0");
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 0 0 0 0");
    loop.setAssist(A);
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 4 -3 0 0");
  });

  it("fresh non-neutral pilot sticks beat assist", async () => {
    loop.start();
    loop.setAssist(A);
    loop.setSticks({ lr: 0, fb: 0, ud: 0, yaw: 7 });
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 0 0 0 7");
  });

  it("a pilot stick of 1 on any axis beats assist", async () => {
    loop.start();
    loop.setAssist(A);
    const cases = [
      [{ lr: 1, fb: 0, ud: 0, yaw: 0 }, "rc 1 0 0 0"],
      [{ lr: 0, fb: -1, ud: 0, yaw: 0 }, "rc 0 -1 0 0"],
      [{ lr: 0, fb: 0, ud: 1, yaw: 0 }, "rc 0 0 1 0"],
      [{ lr: 0, fb: 0, ud: 0, yaw: -1 }, "rc 0 0 0 -1"],
    ] as const;
    for (const [sticks, want] of cases) {
      loop.setSticks(sticks);
      await vi.advanceTimersByTimeAsync(50);
      expect(texts().at(-1)).toBe(want);
    }
  });

  it("neutral or stale pilot sticks let assist through", async () => {
    loop.start();
    loop.setSticks({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    loop.setAssist(A);
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 4 -3 0 0");
    loop.setSticks({ lr: 9, fb: 0, ud: 0, yaw: 0 });
    await vi.advanceTimersByTimeAsync(200);
    expect(texts().at(-1)).toBe("rc 9 0 0 0");
    loop.setAssist(A);
    await vi.advanceTimersByTimeAsync(100);
    expect(texts().at(-1)).toBe("rc 4 -3 0 0");
  });

  it("held or link lost beats assist; null clears it; stop clears it", async () => {
    loop.start();
    loop.setAssist(A);
    loop.hold(true);
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 0 0 0 0");
    loop.hold(false);
    loop.setLinkLost(true);
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 0 0 0 0");
    loop.setLinkLost(false);
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 4 -3 0 0");
    loop.setAssist(null);
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 0 0 0 0");
    loop.setAssist(A);
    loop.stop();
    loop.start();
    await vi.advanceTimersByTimeAsync(50);
    expect(texts().at(-1)).toBe("rc 0 0 0 0");
  });
});
