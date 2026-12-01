import { describe, expect, it } from "vitest";
import { HOLD_BUTTON, HOME_BUTTON, LIGHTS, MAPPING, MARK_BUTTON } from "../src/renderer/app-constants";
import { diffButtons } from "../src/renderer/sticks";

describe("Home on the gamepad", () => {
  it("uses the Menu button (standard index 9), listed with the J key in the help table", () => {
    expect(HOME_BUTTON).toBe(9);
    expect(MAPPING).toContainEqual(["Home (fly back to the board)", "J", "Menu"]);
  });

  it("shares no button with take-off, land, Hold, mark, emergency, the triggers or the speed steps", () => {
    const taken = [0, 1, HOLD_BUTTON, MARK_BUTTON, 4, 5, 6, 7, 12, 13, ...LIGHTS.map(([, i]) => i)];
    expect(taken).not.toContain(HOME_BUTTON);
  });

  it("sees one rising edge while Menu is held, so one Home request per press", () => {
    let prev: boolean[] = [];
    let presses = 0;
    for (const held of [false, true, true, true, false, true]) {
      const now = Array.from({ length: 17 }, (_, i) => i === HOME_BUTTON && held);
      if (diffButtons(prev, now).pressed.includes(HOME_BUTTON)) presses++;
      prev = now;
    }
    expect(presses).toBe(2);
  });
});
