import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { LinkMonitor, type LinkStatus } from "../src/link";

beforeEach(() => vi.useFakeTimers());

afterEach(() => vi.useRealTimers());

describe("LinkMonitor (part 1)", () => {
  it("is lost before the first heartbeat", () => {
    const m = new LinkMonitor();
    m.start();
    expect(m.status).toBe("lost");
    vi.advanceTimersByTime(5000);
    expect(m.status).toBe("lost");
    m.stop();
  });

  it("is ok after a heartbeat, degraded at 500 ms, lost at 2000 ms", () => {
    const m = new LinkMonitor();
    m.start();
    m.heartbeat();
    expect(m.status).toBe("ok");
    vi.advanceTimersByTime(400);
    expect(m.status).toBe("ok");
    vi.advanceTimersByTime(100);
    expect(m.status).toBe("degraded");
    vi.advanceTimersByTime(1400);
    expect(m.status).toBe("degraded");
    vi.advanceTimersByTime(100);
    expect(m.status).toBe("lost");
    m.stop();
  });

  it("recovers on heartbeat and emits only on change", () => {
    const m = new LinkMonitor();
    const seen: LinkStatus[] = [];
    m.onChange((s) => seen.push(s));
    m.start();
    m.heartbeat();
    m.heartbeat();
    vi.advanceTimersByTime(600);
    vi.advanceTimersByTime(600);
    vi.advanceTimersByTime(1000);
    m.heartbeat();
    expect(seen).toEqual(["ok", "degraded", "lost", "ok"]);
    m.stop();
  });
});

describe("LinkMonitor (part 2)", () => {
  it("unsubscribe works", () => {
    const m = new LinkMonitor();
    const seen: LinkStatus[] = [];
    const off = m.onChange((s) => seen.push(s));
    m.start();
    off();
    m.heartbeat();
    expect(seen).toEqual([]);
    m.stop();
  });

  it("stop clears the interval", () => {
    const m = new LinkMonitor();
    m.start();
    m.heartbeat();
    m.stop();
    vi.advanceTimersByTime(5000);
    expect(m.status).toBe("ok");
    expect(vi.getTimerCount()).toBe(0);
  });
});
