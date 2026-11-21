import { describe, expect, it } from "vitest";
import { StickArming } from "../src/renderer/sticks";

const rest = [0, 0, 0, 0];

const keysW = new Set(["KeyW"]);

const none = new Set<string>();

describe("StickArming (part 1)", () => {
  it("is armed with nothing held, on the ground and in the air", () => {
    const a = new StickArming();
    expect(a.update(false, none, rest)).toEqual({ keys: none, padOk: true, armed: true });
    expect(a.update(true, none, rest).armed).toBe(true);
  });

  it("ignores a key held through takeoff until released and pressed again", () => {
    const a = new StickArming();
    a.update(false, keysW, rest);
    let r = a.update(true, keysW, rest);
    expect(r.keys.size).toBe(0);
    expect(r.armed).toBe(false);
    r = a.update(true, keysW, rest);
    expect(r.keys.size).toBe(0);
    r = a.update(true, none, rest);
    expect(r.armed).toBe(true);
    r = a.update(true, keysW, rest);
    expect(r.keys.has("KeyW")).toBe(true);
  });

  it("a fresh press after flying starts works immediately", () => {
    const a = new StickArming();
    a.update(false, none, rest);
    a.update(true, none, rest);
    expect(a.update(true, keysW, rest).keys.has("KeyW")).toBe(true);
  });

  it("ignores a stick held off-centre through takeoff until it is centred", () => {
    const a = new StickArming();
    a.update(false, none, [0, 0, 0, 0.8]);
    let r = a.update(true, none, [0, 0, 0, 0.8]);
    expect(r.padOk).toBe(false);
    expect(r.armed).toBe(false);
    r = a.update(true, none, [0, 0, 0, 0.5]);
    expect(r.padOk).toBe(false);
    r = a.update(true, none, [0.1, -0.1, 0, 0.15]);
    expect(r.padOk).toBe(true);
    r = a.update(true, none, [0, 0, 0, 0.8]);
    expect(r.padOk).toBe(true);
  });
});

describe("StickArming (part 2)", () => {
  it("disarms again on every later entry into flying", () => {
    const a = new StickArming();
    a.update(true, none, rest);
    a.update(false, none, rest);
    a.update(false, keysW, [0, 0, 0, 1]);
    const r = a.update(true, keysW, [0, 0, 0, 1]);
    expect(r.keys.size).toBe(0);
    expect(r.padOk).toBe(false);
  });

  it("a pad that shows up off-centre in flight is not live until centred; no pad never blocks", () => {
    const a = new StickArming();
    expect(a.update(true, none, null).padOk).toBe(true);
    expect(a.update(true, none, [1, 0, 0, 0]).padOk).toBe(false);
    expect(a.update(true, none, rest).padOk).toBe(true);
  });

  it("rearm() while flying ignores held keys and the pad again, as on entering flying", () => {
    const a = new StickArming();
    a.update(true, none, rest);
    expect(a.update(true, keysW, rest).keys.has("KeyW")).toBe(true);
    a.rearm();
    let r = a.update(true, keysW, rest);
    expect(r.keys.size).toBe(0);
    expect(r.armed).toBe(false);
    r = a.update(true, none, rest);
    expect(r.armed).toBe(true);
    expect(a.update(true, keysW, rest).keys.has("KeyW")).toBe(true);
  });

  it("R9: a pad appearing or changing mid-flight must rest before its sticks count", () => {
    const a = new StickArming();
    a.update(true, none, null, 0.15, null);
    expect(a.update(true, none, [0.8, 0, 0, 0], 0.15, "0:Xbox").padOk).toBe(false);
    expect(a.update(true, none, rest, 0.15, "0:Xbox").padOk).toBe(true);
    // same pad, same key: stays armed
    expect(a.update(true, none, [0.8, 0, 0, 0], 0.15, "0:Xbox").padOk).toBe(true);
    // the chosen pad changes (index or id): disarmed again
    expect(a.update(true, none, [0.8, 0, 0, 0], 0.15, "1:Xbox").padOk).toBe(false);
    expect(a.update(true, none, rest, 0.15, "1:Xbox").padOk).toBe(true);
    expect(a.update(true, none, [0.8, 0, 0, 0], 0.15, "1:Other").padOk).toBe(false);
  });
});

describe("StickArming (part 3)", () => {
  it("R9: on the ground a pad change does not disarm", () => {
    const a = new StickArming();
    a.update(false, none, rest, 0.15, "0:Xbox");
    expect(a.update(false, none, rest, 0.15, "1:Xbox").padOk).toBe(true);
  });

  it("a pressed trigger blocks arming until both triggers are at most 0.05", () => {
    const a = new StickArming();
    a.update(false, none, rest);
    let r = a.update(true, none, rest, 0.15, undefined, [0, 0.8]);
    expect(r.padOk).toBe(false);
    expect(r.armed).toBe(false);
    r = a.update(true, none, rest, 0.15, undefined, [0.06, 0]);
    expect(r.padOk).toBe(false);
    r = a.update(true, none, rest, 0.15, undefined, [0.05, 0.05]);
    expect(r.padOk).toBe(true);
    expect(r.armed).toBe(true);
  });
});
