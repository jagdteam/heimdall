import { describe, expect, it } from "vitest";
import type { Sticks } from "@gjallarhorn/tello-core";
import { StickSender } from "../src/renderer/stick-sender";

const N: Sticks = { lr: 0, fb: 0, ud: 0, yaw: 0 };
const F: Sticks = { lr: 0, fb: 30, ud: 0, yaw: 0 };

function make() {
  let t = 0;
  const sent: Sticks[] = [];
  const s = new StickSender((x) => sent.push(x), () => t);
  return { s, sent, at: (ms: number) => (t = ms) };
}

describe("StickSender (part 1)", () => {
  it("sends nothing while neutral from the start", () => {
    const { s, sent, at } = make();
    s.update(N);
    at(1000);
    s.update(N);
    expect(sent).toEqual([]);
  });

  it("sends when the sticks change", () => {
    const { s, sent, at } = make();
    s.update(F);
    at(10);
    s.update({ ...F, fb: 40 });
    expect(sent).toEqual([F, { ...F, fb: 40 }]);
  });

  it("does not re-send an unchanged value before 100 ms", () => {
    const { s, sent, at } = make();
    s.update(F);
    at(99);
    s.update(F);
    expect(sent).toHaveLength(1);
  });

  it("re-sends an unchanged non-zero value every 100 ms", () => {
    const { s, sent, at } = make();
    s.update(F);
    at(100);
    s.update(F);
    expect(sent).toHaveLength(2);
    at(150);
    s.update(F);
    expect(sent).toHaveLength(2);
    at(200);
    s.update(F);
    expect(sent).toHaveLength(3);
  });
});

describe("StickSender (part 2)", () => {
  it("sends neutral once, then stops", () => {
    const { s, sent, at } = make();
    s.update(F);
    at(20);
    s.update(N);
    expect(sent).toEqual([F, N]);
    at(500);
    s.update(N);
    at(1000);
    s.update(N);
    expect(sent).toHaveLength(2);
  });

  it("sends again after neutral when sticks move", () => {
    const { s, sent, at } = make();
    s.update(F);
    s.update(N);
    at(5);
    s.update(F);
    expect(sent).toEqual([F, N, F]);
  });

  it("sends a copy, not the caller's object", () => {
    const { s, sent } = make();
    const x = { ...F };
    s.update(x);
    x.fb = 99;
    expect(sent[0]).toEqual(F);
  });
});
