import { describe, expect, it } from "vitest";
import {
  choosePad,
  combineSticks,
  diffButtons,
  gamepadSticks,
  isNeutral,
  keyboardSticks,
  listPads,
} from "../src/renderer/sticks";

const keys = (...k: string[]) => new Set(k);

describe("keyboardSticks", () => {
  it("is neutral with no keys", () => {
    expect(keyboardSticks(keys(), false, 100)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
  });
  it("maps the eight codes at base magnitude 50", () => {
    expect(keyboardSticks(keys("KeyW"), false, 100)).toEqual({ lr: 0, fb: 50, ud: 0, yaw: 0 });
    expect(keyboardSticks(keys("KeyS"), false, 100).fb).toBe(-50);
    expect(keyboardSticks(keys("KeyD"), false, 100).lr).toBe(50);
    expect(keyboardSticks(keys("KeyA"), false, 100).lr).toBe(-50);
    expect(keyboardSticks(keys("ArrowUp"), false, 100).ud).toBe(50);
    expect(keyboardSticks(keys("ArrowDown"), false, 100).ud).toBe(-50);
    expect(keyboardSticks(keys("ArrowRight"), false, 100).yaw).toBe(50);
    expect(keyboardSticks(keys("ArrowLeft"), false, 100).yaw).toBe(-50);
  });
  it("shift doubles to 100", () => {
    expect(keyboardSticks(keys("KeyW", "KeyD"), true, 100)).toEqual({ lr: 100, fb: 100, ud: 0, yaw: 0 });
  });
  it("opposite keys cancel", () => {
    const all = keys("KeyW", "KeyS", "KeyA", "KeyD", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight");
    expect(keyboardSticks(all, true, 100)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
  });
  it("scales by maxPct and rounds", () => {
    expect(keyboardSticks(keys("KeyW"), true, 50).fb).toBe(50);
    expect(keyboardSticks(keys("KeyW"), false, 50).fb).toBe(25);
    expect(keyboardSticks(keys("KeyW"), false, 10).fb).toBe(5);
    expect(keyboardSticks(keys("KeyW"), false, 30).fb).toBe(15);
    expect(keyboardSticks(keys("KeyW"), false, 25).fb).toBe(13); // 12.5 rounds up
  });
  it("ignores other keys", () => {
    expect(isNeutral(keyboardSticks(keys("KeyQ", "Space"), false, 100))).toBe(true);
  });
});

describe("gamepadSticks", () => {
  it("is neutral at rest and with missing axes", () => {
    expect(gamepadSticks([0, 0, 0, 0], 100)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    expect(gamepadSticks([], 100)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    expect(gamepadSticks([1], 100)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 100 });
  });
  it("maps Mode 2 and inverts Y", () => {
    // axes: 0 left X = yaw, 1 left Y = ud, 2 right X = lr, 3 right Y = fb
    expect(gamepadSticks([1, 0, 0, 0], 100).yaw).toBe(100);
    expect(gamepadSticks([0, -1, 0, 0], 100).ud).toBe(100);
    expect(gamepadSticks([0, 1, 0, 0], 100).ud).toBe(-100);
    expect(gamepadSticks([0, 0, 1, 0], 100).lr).toBe(100);
    expect(gamepadSticks([0, 0, 0, -1], 100).fb).toBe(100);
    expect(gamepadSticks([0, 0, 0, 1], 100).fb).toBe(-100);
  });
  it("applies the deadzone edge", () => {
    expect(gamepadSticks([0.15, 0, 0, 0], 100).yaw).toBe(0);
    expect(gamepadSticks([-0.15, 0, 0, 0], 100).yaw).toBe(0);
    expect(gamepadSticks([0.16, 0, 0, 0], 100).yaw).toBeLessThanOrEqual(2);
    expect(gamepadSticks([0.3, 0, 0, 0], 100).yaw).toBeGreaterThan(0);
  });
  it("rescales past the deadzone and applies expo", () => {
    // x = 0.575 -> (0.575-0.15)/0.85 = 0.5 ; expo 0.3: 0.7*0.5 + 0.3*0.125 = 0.3875 -> 39
    expect(gamepadSticks([0.575, 0, 0, 0], 100).yaw).toBe(39);
    expect(gamepadSticks([-0.575, 0, 0, 0], 100).yaw).toBe(-39);
  });
  it("expo shape: softer in the middle, full at the end", () => {
    const mid = gamepadSticks([0.575, 0, 0, 0], 100, 0.15, 0.3).yaw;
    const linear = gamepadSticks([0.575, 0, 0, 0], 100, 0.15, 0).yaw;
    expect(linear).toBe(50);
    expect(mid).toBeLessThan(linear);
    expect(gamepadSticks([1, 0, 0, 0], 100, 0.15, 0.3).yaw).toBe(100);
  });
  it("scales by maxPct", () => {
    expect(gamepadSticks([1, 0, 0, 0], 50).yaw).toBe(50);
    expect(gamepadSticks([1, 0, 0, 0], 10).yaw).toBe(10);
  });
  it("clamps out-of-range axes", () => {
    expect(gamepadSticks([5, 0, 0, 0], 100).yaw).toBe(100);
    expect(gamepadSticks([-5, 0, 0, 0], 100).yaw).toBe(-100);
  });
  it("never returns -0", () => {
    const s = gamepadSticks([-0.01, 0.01, -0.01, 0.01], 100);
    for (const v of [s.lr, s.fb, s.ud, s.yaw]) expect(Object.is(v, -0)).toBe(false);
  });
});

describe("combineSticks / isNeutral", () => {
  it("takes the larger magnitude per axis", () => {
    expect(combineSticks({ lr: 10, fb: -50, ud: 0, yaw: -20 }, { lr: -30, fb: 20, ud: 5, yaw: 20 })).toEqual({
      lr: -30,
      fb: -50,
      ud: 5,
      yaw: -20,
    });
  });
  it("isNeutral", () => {
    expect(isNeutral({ lr: 0, fb: 0, ud: 0, yaw: 0 })).toBe(true);
    expect(isNeutral({ lr: 0, fb: 0, ud: 0, yaw: 1 })).toBe(false);
  });
});

describe("diffButtons", () => {
  it("reports presses and releases", () => {
    expect(diffButtons([false, true, false], [true, false, false])).toEqual({ pressed: [0], released: [1] });
  });
  it("handles different lengths", () => {
    expect(diffButtons([], [false, true])).toEqual({ pressed: [1], released: [] });
    expect(diffButtons([true, true], [])).toEqual({ pressed: [], released: [0, 1] });
  });
});

describe("listPads / choosePad", () => {
  const pad = (index: number, id: string, mapping = "standard", connected = true) => ({ index, id, mapping, connected });

  it("lists only connected pads and skips nulls", () => {
    const list = listPads([null, pad(1, "A"), pad(2, "B", "standard", false), pad(3, "C", "")]);
    expect(list).toEqual([
      { index: 1, id: "A", mapping: "standard", connected: true },
      { index: 3, id: "C", mapping: "", connected: true },
    ]);
  });
  it("R9: keeps the preferred pad by id, even when its index moved", () => {
    expect(choosePad(listPads([pad(0, "Xbox One Controller"), pad(1, "Other")]), "Other")).toBe(1);
    expect(choosePad(listPads([pad(0, "Other"), pad(1, "Xbox One Controller")]), "Other")).toBe(0);
  });
  it("R9: ignores a preferred id that is gone or not standard", () => {
    const list = listPads([pad(0, "Xbox One Controller"), pad(1, "Other", "")]);
    expect(choosePad(list, "Other")).toBe(0);
    expect(choosePad(list, "Missing")).toBe(0);
  });
  it("prefers a standard pad whose id mentions xbox, case-insensitively", () => {
    const list = listPads([pad(0, "Bigscreen Gamepad Emulation Bus"), pad(1, "XBOX Wireless Controller")]);
    expect(choosePad(list, null)).toBe(1);
  });
  it("falls back to the first standard pad, then null", () => {
    expect(choosePad(listPads([pad(0, "Odd", ""), pad(1, "Bus"), pad(2, "Bus2")]), null)).toBe(1);
    expect(choosePad(listPads([pad(0, "Odd", "")]), null)).toBeNull();
    expect(choosePad([], null)).toBeNull();
  });
});
