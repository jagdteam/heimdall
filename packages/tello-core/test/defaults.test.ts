import { describe, it, expect } from "vitest";
import { TELLO_DEFAULTS } from "../src/defaults";

describe("TELLO_DEFAULTS", () => {
  it("uses the Tello ip and ports", () => {
    expect(TELLO_DEFAULTS.ip).toBe("192.168.10.1");
    expect(TELLO_DEFAULTS.commandPort).toBe(8889);
    expect(TELLO_DEFAULTS.statePort).toBe(8890);
    expect(TELLO_DEFAULTS.videoPort).toBe(11111);
  });
  it("sends rc faster than the auto-land silence window", () => {
    expect(TELLO_DEFAULTS.rcIntervalMs).toBeLessThan(TELLO_DEFAULTS.autoLandSilenceMs);
  });
});
