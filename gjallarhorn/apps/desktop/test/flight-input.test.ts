import { describe, expect, it, vi } from "vitest";
import {
  onBlur,
  onKeyDown,
  onKeyUp,
  onPointerDown,
  onPointerEnd,
  onVmChange,
  shouldConfirm,
  type InputDeps,
} from "../src/renderer/flight-input";

function make(vm: { landEnabled: boolean; emergencyEnabled: boolean }, holding = false) {
  const hold = { begin: vi.fn(), end: vi.fn(), holding };
  const land = vi.fn();
  const deps: InputDeps = { getVm: () => vm, land, hold };
  return { deps, hold, land };
}
const key = (code: string, repeat = false) => ({ code, repeat, preventDefault: vi.fn() });
const on = { landEnabled: true, emergencyEnabled: true };
const off = { landEnabled: false, emergencyEnabled: false };

describe("flight-input keys", () => {
  it("Space prevents default and lands only when land is enabled", () => {
    const a = make(on);
    const e = key("Space");
    onKeyDown(e, a.deps);
    expect(e.preventDefault).toHaveBeenCalled();
    expect(a.land).toHaveBeenCalledTimes(1);
    const b = make(off);
    const e2 = key("Space");
    onKeyDown(e2, b.deps);
    expect(e2.preventDefault).toHaveBeenCalled();
    expect(b.land).not.toHaveBeenCalled();
  });

  it("ignores a repeated Space", () => {
    const a = make(on);
    const e = key("Space", true);
    onKeyDown(e, a.deps);
    expect(a.land).not.toHaveBeenCalled();
  });

  it("Escape begins the hold only when emergency is enabled and not on repeat", () => {
    const a = make(on);
    onKeyDown(key("Escape"), a.deps);
    expect(a.hold.begin).toHaveBeenCalledTimes(1);
    onKeyDown(key("Escape", true), a.deps);
    expect(a.hold.begin).toHaveBeenCalledTimes(1);
    const b = make(off);
    onKeyDown(key("Escape"), b.deps);
    expect(b.hold.begin).not.toHaveBeenCalled();
  });

  it("Escape keyup and blur end the hold; other keys do not", () => {
    const a = make(on);
    onKeyUp({ code: "Escape" }, a.deps);
    expect(a.hold.end).toHaveBeenCalledTimes(1);
    onKeyUp({ code: "KeyA" }, a.deps);
    expect(a.hold.end).toHaveBeenCalledTimes(1);
    onBlur(a.deps);
    expect(a.hold.end).toHaveBeenCalledTimes(2);
  });
});

describe("flight-input pointer", () => {
  it("only the primary button begins the hold, and only when emergency is enabled", () => {
    const a = make(on);
    onPointerDown({ button: 2 }, a.deps);
    onPointerDown({ button: 1 }, a.deps);
    expect(a.hold.begin).not.toHaveBeenCalled();
    onPointerDown({ button: 0 }, a.deps);
    expect(a.hold.begin).toHaveBeenCalledTimes(1);
    const b = make(off);
    onPointerDown({ button: 0 }, b.deps);
    expect(b.hold.begin).not.toHaveBeenCalled();
  });

  it("pointer up, leave and cancel end the hold", () => {
    const a = make(on);
    onPointerEnd(a.deps);
    expect(a.hold.end).toHaveBeenCalledTimes(1);
  });
});

describe("flight-input vm changes", () => {
  it("ends a running hold when emergency turns off", () => {
    const a = make(on, true);
    onVmChange(off, a.deps);
    expect(a.hold.end).toHaveBeenCalledTimes(1);
  });

  it("leaves the hold alone when emergency stays on or nothing is held", () => {
    const a = make(on, true);
    onVmChange(on, a.deps);
    expect(a.hold.end).not.toHaveBeenCalled();
    const b = make(off, false);
    onVmChange(off, b.deps);
    expect(b.hold.end).not.toHaveBeenCalled();
  });

  it("shouldConfirm re-checks emergencyEnabled", () => {
    expect(shouldConfirm(on)).toBe(true);
    expect(shouldConfirm(off)).toBe(false);
  });
});
