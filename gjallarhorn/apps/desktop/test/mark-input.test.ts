import { describe, expect, it } from "vitest";
import { LIGHTS, MAPPING, MARK_BUTTON } from "../src/renderer/app-constants";
import { diffButtons } from "../src/renderer/sticks";

describe("Mark on the gamepad", () => {
  it("uses the Y button (standard index 3), shown as a light and in the help table", () => {
    expect(MARK_BUTTON).toBe(3);
    expect(LIGHTS).toContainEqual(["Y", 3]);
    expect(MAPPING).toContainEqual(["Mark (drift check)", "M", "Y"]);
  });

  it("sees one rising edge while Y is held, so one mark per press", () => {
    const y = (on: boolean) => [false, false, false, on];
    let prev: boolean[] = y(false);
    let marks = 0;
    for (const now of [y(false), y(true), y(true), y(true), y(false), y(true)]) {
      if (diffButtons(prev, now).pressed.includes(MARK_BUTTON)) marks++;
      prev = now;
    }
    expect(marks).toBe(2);
  });
});
