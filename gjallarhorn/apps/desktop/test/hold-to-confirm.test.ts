import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HoldToConfirm } from "../src/renderer/hold-to-confirm";

describe("HoldToConfirm (part 1)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("confirms at 1000 ms, not 999", () => {
    const onConfirm = vi.fn();
    const h = new HoldToConfirm({ onConfirm });
    h.begin();
    expect(h.holding).toBe(true);
    vi.advanceTimersByTime(999);
    expect(onConfirm).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(h.holding).toBe(false);
  });

  it("confirms exactly once per hold and resets progress", () => {
    const onConfirm = vi.fn();
    const onProgress = vi.fn();
    const h = new HoldToConfirm({ onConfirm, onProgress });
    h.begin();
    vi.advanceTimersByTime(3000);
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onProgress).toHaveBeenLastCalledWith(0);
    const mid = onProgress.mock.calls.map((c) => c[0] as number).filter((p) => p > 0);
    expect(mid.length).toBeGreaterThan(0);
    for (const p of mid) expect(p).toBeLessThanOrEqual(1);
  });

  it("reports progress rising towards 1", () => {
    const onProgress = vi.fn();
    const h = new HoldToConfirm({ onConfirm: () => {}, onProgress });
    h.begin();
    vi.advanceTimersByTime(500);
    const p = onProgress.mock.calls[onProgress.mock.calls.length - 1]![0] as number;
    expect(p).toBeGreaterThan(0.4);
    expect(p).toBeLessThan(0.6);
  });
});

describe("HoldToConfirm (part 2)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("cancels on early end and never confirms", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    const onProgress = vi.fn();
    const h = new HoldToConfirm({ onConfirm, onCancel, onProgress });
    h.begin();
    vi.advanceTimersByTime(500);
    h.end();
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onProgress).toHaveBeenLastCalledWith(0);
    expect(h.holding).toBe(false);
    vi.advanceTimersByTime(2000);
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("ignores end after confirm and end when not holding", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    const h = new HoldToConfirm({ onConfirm, onCancel });
    h.end();
    h.begin();
    vi.advanceTimersByTime(1000);
    h.end();
    expect(onCancel).not.toHaveBeenCalled();
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});

describe("HoldToConfirm (part 3)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("ignores repeated begin", () => {
    const onConfirm = vi.fn();
    const h = new HoldToConfirm({ onConfirm });
    h.begin();
    vi.advanceTimersByTime(600);
    h.begin();
    vi.advanceTimersByTime(400);
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("confirms again on a second hold", () => {
    const onConfirm = vi.fn();
    const h = new HoldToConfirm({ onConfirm });
    h.begin();
    vi.advanceTimersByTime(1000);
    h.begin();
    vi.advanceTimersByTime(1000);
    expect(onConfirm).toHaveBeenCalledTimes(2);
  });

  it("honours a custom holdMs", () => {
    const onConfirm = vi.fn();
    const h = new HoldToConfirm({ holdMs: 200, onConfirm });
    h.begin();
    vi.advanceTimersByTime(199);
    expect(onConfirm).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});

describe("emergency hold", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("is 0.5 s: confirms at 500 ms, not 499", async () => {
    const { createEmergencyHold, EMERGENCY_HOLD_MS } = await import("../src/renderer/hold-to-confirm");
    expect(EMERGENCY_HOLD_MS).toBe(500);
    const onConfirm = vi.fn();
    const h = createEmergencyHold({ onConfirm });
    h.begin();
    vi.advanceTimersByTime(499);
    expect(onConfirm).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("the button, Esc (both share `hold`) and LB+RB (`padEmergency`) all use it; other holds stay 1 s", async () => {
    const { readFileSync } = await import("node:fs");
    // App.tsx was split by responsibility; the checks below scan all the files that hold its former code
    const files = [
      "App.tsx",
      "app-constants.ts",
      "hooks/use-hold-buttons.ts",
      "components/hold-buttons.tsx",
      "components/controls-panel.tsx",
      "components/input-panel.tsx",
    ];
    const src = files.map((f) => readFileSync(new URL(`../src/renderer/${f}`, import.meta.url), "utf8")).join("\n");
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
