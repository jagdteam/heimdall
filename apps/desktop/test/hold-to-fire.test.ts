import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HoldToFire } from "../src/renderer/hold-to-fire";

describe("HoldToFire", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("fires at 1000 ms, not 999", () => {
    const onFire = vi.fn();
    const h = new HoldToFire({ onFire });
    h.begin();
    expect(h.holding).toBe(true);
    vi.advanceTimersByTime(999);
    expect(onFire).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(onFire).toHaveBeenCalledTimes(1);
    expect(h.holding).toBe(false);
  });

  it("fires exactly once per hold and resets progress", () => {
    const onFire = vi.fn();
    const onProgress = vi.fn();
    const h = new HoldToFire({ onFire, onProgress });
    h.begin();
    vi.advanceTimersByTime(3000);
    expect(onFire).toHaveBeenCalledTimes(1);
    expect(onProgress).toHaveBeenLastCalledWith(0);
    const mid = onProgress.mock.calls.map((c) => c[0] as number).filter((p) => p > 0);
    expect(mid.length).toBeGreaterThan(0);
    for (const p of mid) expect(p).toBeLessThanOrEqual(1);
  });

  it("reports progress rising towards 1", () => {
    const onProgress = vi.fn();
    const h = new HoldToFire({ onFire: () => {}, onProgress });
    h.begin();
    vi.advanceTimersByTime(500);
    const p = onProgress.mock.calls[onProgress.mock.calls.length - 1]![0] as number;
    expect(p).toBeGreaterThan(0.4);
    expect(p).toBeLessThan(0.6);
  });

  it("cancels on early end and never fires", () => {
    const onFire = vi.fn();
    const onCancel = vi.fn();
    const onProgress = vi.fn();
    const h = new HoldToFire({ onFire, onCancel, onProgress });
    h.begin();
    vi.advanceTimersByTime(500);
    h.end();
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onProgress).toHaveBeenLastCalledWith(0);
    expect(h.holding).toBe(false);
    vi.advanceTimersByTime(2000);
    expect(onFire).not.toHaveBeenCalled();
  });

  it("ignores end after fire and end when not holding", () => {
    const onFire = vi.fn();
    const onCancel = vi.fn();
    const h = new HoldToFire({ onFire, onCancel });
    h.end();
    h.begin();
    vi.advanceTimersByTime(1000);
    h.end();
    expect(onCancel).not.toHaveBeenCalled();
    expect(onFire).toHaveBeenCalledTimes(1);
  });

  it("ignores repeated begin", () => {
    const onFire = vi.fn();
    const h = new HoldToFire({ onFire });
    h.begin();
    vi.advanceTimersByTime(600);
    h.begin();
    vi.advanceTimersByTime(400);
    expect(onFire).toHaveBeenCalledTimes(1);
  });

  it("fires again on a second hold", () => {
    const onFire = vi.fn();
    const h = new HoldToFire({ onFire });
    h.begin();
    vi.advanceTimersByTime(1000);
    h.begin();
    vi.advanceTimersByTime(1000);
    expect(onFire).toHaveBeenCalledTimes(2);
  });

  it("honours a custom holdMs", () => {
    const onFire = vi.fn();
    const h = new HoldToFire({ holdMs: 200, onFire });
    h.begin();
    vi.advanceTimersByTime(199);
    expect(onFire).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(onFire).toHaveBeenCalledTimes(1);
  });
});
