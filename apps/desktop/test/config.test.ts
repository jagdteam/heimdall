import { describe, expect, it, vi } from "vitest";
import { parsePort } from "../src/main/config";

describe("parsePort", () => {
  it("uses the default when unset", () => {
    const warn = vi.fn();
    expect(parsePort("X", undefined, 8889, warn)).toBe(8889);
    expect(warn).not.toHaveBeenCalled();
  });

  it("accepts integers 1..65535", () => {
    const warn = vi.fn();
    expect(parsePort("X", "1", 8889, warn)).toBe(1);
    expect(parsePort("X", "65535", 8889, warn)).toBe(65535);
    expect(parsePort("X", "28889", 8889, warn)).toBe(28889);
    expect(warn).not.toHaveBeenCalled();
  });

  it("falls back and warns for anything else", () => {
    for (const bad of ["0", "65536", "-3", "80.5", "abc", "", "1e3", " "]) {
      const warn = vi.fn();
      expect(parsePort("GJALLARHORN_X", bad, 8889, warn)).toBe(8889);
      expect(warn).toHaveBeenCalledTimes(1);
      expect(warn.mock.calls[0]?.[0]).toContain("GJALLARHORN_X");
    }
  });
});
