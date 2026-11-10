import { describe, expect, it, vi } from "vitest";
import {
  UNFOCUSED_BANNER,
  gateSticks,
  holdButtonKeyDown,
  inputActive,
  onHoldButtonDown,
  padHoldConfirms,
  showUnfocusedBanner,
} from "../src/renderer/input-gate";

const neutral = { lr: 0, fb: 0, ud: 0, yaw: 0 };
const pushed = { lr: 30, fb: -20, ud: 10, yaw: 5 };
const pad = (index: number, id: string, pressed: boolean[], connected = true) => ({
  index,
  id,
  connected,
  buttons: pressed.map((p) => ({ pressed: p })),
});

describe("R3: focus gate", () => {
  it("input is active only when focused and visible", () => {
    expect(inputActive(true, false)).toBe(true);
    expect(inputActive(false, false)).toBe(false);
    expect(inputActive(true, true)).toBe(false);
  });
  it("sticks are neutral when inactive, untouched when active", () => {
    expect(gateSticks(pushed, false)).toEqual(neutral);
    expect(gateSticks(pushed, true)).toEqual(pushed);
  });
  it("banner shows only while the drone may be airborne and input is inactive", () => {
    expect(showUnfocusedBanner(true, false)).toBe(true);
    expect(showUnfocusedBanner(true, true)).toBe(false);
    expect(showUnfocusedBanner(false, false)).toBe(false);
    expect(UNFOCUSED_BANNER).toBe(
      "GJ is not focused: sticks are paused. Click the GJ window to fly; Emergency: hold LB+RB or click GJ and hold Esc.",
    );
  });
});

describe("R4: pad hold re-check at confirm time", () => {
  const chosen = { index: 0, id: "Xbox" };
  it("confirms when the chosen pad still holds every button and the view model allows it", () => {
    expect(
      padHoldConfirms({ pads: [pad(0, "Xbox", [false, false, false, false, true, true])], chosen, buttons: [4, 5], allowed: true }),
    ).toBe(true);
  });
  it("does not confirm when a button was released", () => {
    expect(
      padHoldConfirms({ pads: [pad(0, "Xbox", [false, false, false, false, true, false])], chosen, buttons: [4, 5], allowed: true }),
    ).toBe(false);
  });
  it("does not confirm when the view model no longer allows it", () => {
    expect(padHoldConfirms({ pads: [pad(0, "Xbox", [true])], chosen, buttons: [0], allowed: false })).toBe(false);
  });
  it("does not confirm when the pad is gone, disconnected, replaced or nothing is chosen", () => {
    expect(padHoldConfirms({ pads: [null], chosen, buttons: [0], allowed: true })).toBe(false);
    expect(padHoldConfirms({ pads: [pad(0, "Xbox", [true], false)], chosen, buttons: [0], allowed: true })).toBe(false);
    expect(padHoldConfirms({ pads: [pad(0, "Other", [true])], chosen, buttons: [0], allowed: true })).toBe(false);
    expect(padHoldConfirms({ pads: [pad(0, "Xbox", [true])], chosen: null, buttons: [0], allowed: true })).toBe(false);
  });
});

describe("R5: press-and-hold buttons", () => {
  it("only the primary button starts the hold, and only when enabled and not already holding", () => {
    const hold = { begin: vi.fn(), end: vi.fn(), holding: false };
    onHoldButtonDown({ button: 0 }, true, hold);
    expect(hold.begin).toHaveBeenCalledTimes(1);
    onHoldButtonDown({ button: 2 }, true, hold);
    onHoldButtonDown({ button: 0 }, false, hold);
    expect(hold.begin).toHaveBeenCalledTimes(1);
    const busy = { begin: vi.fn(), end: vi.fn(), holding: true };
    onHoldButtonDown({ button: 0 }, true, busy);
    expect(busy.begin).not.toHaveBeenCalled();
  });
  it("Enter and Space never activate the button", () => {
    for (const code of ["Enter", "NumpadEnter", "Space"]) {
      const e = { code, preventDefault: vi.fn() };
      holdButtonKeyDown(e);
      expect(e.preventDefault).toHaveBeenCalled();
    }
    const other = { code: "KeyW", preventDefault: vi.fn() };
    holdButtonKeyDown(other);
    expect(other.preventDefault).not.toHaveBeenCalled();
  });
});
