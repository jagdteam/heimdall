import { describe, expect, it } from "vitest";
import {
  choosePad,
  combineSticks,
  diffButtons,
  gamepadSticks,
  loadSpeed,
  stepSpeed,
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

const btns = (lt = 0, rt = 0) => {
  const b = Array.from({ length: 16 }, () => ({ value: 0 }));
  b[6] = { value: lt };
  b[7] = { value: rt };
  return b;
};
const NOB = btns();

describe("gamepadSticks (part 1)", () => {
  it("is neutral at rest and with missing axes or buttons", () => {
    expect(gamepadSticks([0, 0, 0, 0], NOB, 100)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    expect(gamepadSticks([], [], 100)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    expect(gamepadSticks([1], [], 100)).toEqual({ lr: 100, fb: 0, ud: 0, yaw: 0 });
  });

  it("maps the new layout: left X = lr, left Y = fb (up = forward), right X = yaw, right Y unused", () => {
    expect(gamepadSticks([1, 0, 0, 0], NOB, 100).lr).toBe(100);
    expect(gamepadSticks([-1, 0, 0, 0], NOB, 100).lr).toBe(-100);
    expect(gamepadSticks([0, -1, 0, 0], NOB, 100).fb).toBe(100);
    expect(gamepadSticks([0, 1, 0, 0], NOB, 100).fb).toBe(-100);
    expect(gamepadSticks([0, 0, 1, 0], NOB, 100).yaw).toBe(100);
    expect(gamepadSticks([0, 0, -1, 0], NOB, 100).yaw).toBe(-100);
    expect(gamepadSticks([0, 0, 0, 1], NOB, 100)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    expect(gamepadSticks([0, 0, 0, -1], NOB, 100)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
  });

  it("triggers: RT only = up, LT only = down, both = cancel", () => {
    expect(gamepadSticks([0, 0, 0, 0], btns(0, 1), 100).ud).toBe(100);
    expect(gamepadSticks([0, 0, 0, 0], btns(1, 0), 100).ud).toBe(-100);
    expect(gamepadSticks([0, 0, 0, 0], btns(1, 1), 100).ud).toBe(0);
    expect(gamepadSticks([0, 0, 0, 0], btns(0, 0.5), 100).ud).toBeGreaterThan(0);
  });

  it("trigger deadzone 0.05, rescaled above it", () => {
    expect(gamepadSticks([0, 0, 0, 0], btns(0, 0.05), 100).ud).toBe(0);
    expect(gamepadSticks([0, 0, 0, 0], btns(0.05, 0), 100).ud).toBe(0);
    expect(gamepadSticks([0, 0, 0, 0], btns(0, 0.525), 100).ud).toBe(50);
    expect(gamepadSticks([0, 0, 0, 0], btns(0, 1), 100).ud).toBe(100);
  });

  it("applies the stick deadzone edge", () => {
    expect(gamepadSticks([0.15, 0, 0, 0], NOB, 100).lr).toBe(0);
    expect(gamepadSticks([-0.15, 0, 0, 0], NOB, 100).lr).toBe(0);
    expect(gamepadSticks([0.16, 0, 0, 0], NOB, 100).lr).toBeLessThanOrEqual(2);
    expect(gamepadSticks([0.3, 0, 0, 0], NOB, 100).lr).toBeGreaterThan(0);
  });

  it("default expo is 0 (linear): full stick at maxPct 100 gives 100", () => {
    expect(gamepadSticks([1, 0, 0, 0], NOB, 100).lr).toBe(100);
    expect(gamepadSticks([0.575, 0, 0, 0], NOB, 100).lr).toBe(50);
    expect(gamepadSticks([-0.575, 0, 0, 0], NOB, 100).lr).toBe(-50);
  });
});

describe("gamepadSticks (part 2)", () => {
  it("expo can still be passed: softer in the middle, full at the end", () => {
    expect(gamepadSticks([0.575, 0, 0, 0], NOB, 100, 0.15, 0.3).lr).toBe(39);
    expect(gamepadSticks([1, 0, 0, 0], NOB, 100, 0.15, 0.3).lr).toBe(100);
  });

  it("scales by maxPct", () => {
    expect(gamepadSticks([1, 0, 0, 0], NOB, 50).lr).toBe(50);
    expect(gamepadSticks([1, 0, 0, 0], NOB, 10).lr).toBe(10);
    expect(gamepadSticks([0, 0, 0, 0], btns(0, 1), 50).ud).toBe(50);
  });

  it("clamps out-of-range axes", () => {
    expect(gamepadSticks([5, 0, 0, 0], NOB, 100).lr).toBe(100);
    expect(gamepadSticks([-5, 0, 0, 0], NOB, 100).lr).toBe(-100);
  });

  it("never returns -0", () => {
    const s = gamepadSticks([-0.01, 0.01, -0.01, 0.01], NOB, 100);
    for (const v of [s.lr, s.fb, s.ud, s.yaw]) expect(Object.is(v, -0)).toBe(false);
  });
});

describe("speed limit (part 1)", () => {
  const store = (init: Record<string, string> = {}) => {
    const m = new Map(Object.entries(init));
    return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), m };
  };

  it("defaults to 100 when nothing is stored", () => {
    expect(loadSpeed(store())).toBe(100);
  });

  it("migrates a stored 50 to 100 once", () => {
    const s = store({ "gj.maxPct": "50" });
    expect(loadSpeed(s)).toBe(100);
    expect(s.m.get("gj.maxPct")).toBe("100");
    expect(s.m.get("gj.maxPctV2")).toBe("1");
    // the user then picks 50 on purpose: it must stay
    s.setItem("gj.maxPct", "50");
    expect(loadSpeed(s)).toBe(50);
  });

  it("a 50 set on purpose after a fresh start survives the next load", () => {
    const s = store();
    expect(loadSpeed(s)).toBe(100);
    expect(s.m.get("gj.maxPctV2")).toBe("1");
    s.setItem("gj.maxPct", "50");
    expect(loadSpeed(s)).toBe(50);
    expect(loadSpeed(s)).toBe(50);
  });

  it("an old 50 with no marker becomes 100, then a deliberate 50 stays", () => {
    const s = store({ "gj.maxPct": "50" });
    expect(loadSpeed(s)).toBe(100);
    s.setItem("gj.maxPct", "50");
    expect(loadSpeed(s)).toBe(50);
  });

  it("keeps other stored values", () => {
    expect(loadSpeed(store({ "gj.maxPct": "70" }))).toBe(70);
  });
});

describe("speed limit (part 2)", () => {
  const store = (init: Record<string, string> = {}) => {
    const m = new Map(Object.entries(init));
    return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), m };
  };

  it("D-pad steps by 10 and clamps at 10 and 100", () => {
    expect(stepSpeed(50, 1)).toBe(60);
    expect(stepSpeed(50, -1)).toBe(40);
    expect(stepSpeed(100, 1)).toBe(100);
    expect(stepSpeed(10, -1)).toBe(10);
    expect(stepSpeed(95, 1)).toBe(100);
    expect(stepSpeed(15, -1)).toBe(10);
  });

  it("one press = one step, holding does not repeat", () => {
    let cur = 50;
    let prev: boolean[] = [];
    const frame = (up: boolean) => {
      const now: boolean[] = [];
      now[12] = up;
      const { pressed } = diffButtons(prev, now);
      if (pressed.includes(12)) cur = stepSpeed(cur, 1);
      prev = now;
    };
    frame(true);
    frame(true);
    frame(true);
    expect(cur).toBe(60);
    frame(false);
    frame(true);
    expect(cur).toBe(70);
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
