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

describe("emergency hold", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("is 0.5 s: fires at 500 ms, not 499", async () => {
    const { createEmergencyHold, EMERGENCY_HOLD_MS } = await import("../src/renderer/hold-to-fire");
    expect(EMERGENCY_HOLD_MS).toBe(500);
    const onFire = vi.fn();
    const h = createEmergencyHold({ onFire });
    h.begin();
    vi.advanceTimersByTime(499);
    expect(onFire).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(onFire).toHaveBeenCalledTimes(1);
  });

  it("the button, Esc (both share `hold`) and LB+RB (`padEmergency`) all use it; other holds stay 1 s", async () => {
    const { readFileSync } = await import("node:fs");
    const src = readFileSync(new URL("../src/renderer/App.tsx", import.meta.url), "utf8");
    const use = (name: string) => new RegExp(String.raw`const ${name} = useMemo\(\s*\(\) =>\s*createEmergencyHold\(`).test(src);
    expect(use("hold")).toBe(true);
    expect(use("padEmergency")).toBe(true);
    expect(src).not.toMatch(/Emergency[^\n]*1 s/);
    expect(src).not.toMatch(/Hold Esc 1 s/);
    expect(src).toMatch(/Hold Esc 0\.5 s/);
    expect(src).toMatch(/Hold LB \+ RB 0\.5 s/);
    expect(src).toMatch(/hold 0\.5 s · Esc/);
    expect(src).toMatch(/Hold A 1 s/);
  });
});
