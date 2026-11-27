import { describe, expect, it } from "vitest";
import { HoldController } from "../src/main/hold-controller";
import type { TrackerMessage } from "../src/main/tracker-listener";

const msg = (o: Partial<TrackerMessage> = {}): TrackerMessage => ({ seq: 1, ts: 0, dx: 0, dy: 0, ds: 1, ok: true, ...o });

function started(yaw = 0): HoldController {
  const h = new HoldController();
  h.start(yaw, 0);
  return h;
}

describe("HoldController", () => {
  it("X = +100 gives lr +10", () => {
    const h = started();
    h.onMessage(msg({ dx: 100 }));
    expect(h.nudge(0)).toEqual({ lr: 10, fb: 0, ud: 0, yaw: 0 });
  });

  it("X = +7 is inside the dead zone", () => {
    const h = started();
    h.onMessage(msg({ dx: 7 }));
    expect(h.nudge(0).lr).toBe(0);
  });

  it("X = +500 is clamped to +20, and -500 to -20", () => {
    const h = started();
    h.onMessage(msg({ dx: 500 }));
    expect(h.nudge(0).lr).toBe(20);
    for (let i = 0; i < 4; i++) h.onMessage(msg({ dx: -1000 }));
    expect(h.nudge(0).lr).toBe(-20);
  });

  it("Z = ln(1.05) gives fb -10; Z = ln(1.01) gives 0", () => {
    const a = started();
    a.onMessage(msg({ ds: 1.05 }));
    expect(a.nudge(0).fb).toBe(-10);
    const b = started();
    b.onMessage(msg({ ds: 1.01 }));
    expect(b.nudge(0).fb).toBe(0);
  });

  it("sums several messages", () => {
    const h = started();
    for (let i = 0; i < 10; i++) h.onMessage(msg({ dx: 10 }));
    expect(h.nudge(0).lr).toBe(10);
  });

  it("removes a turn: sum(dx) = -146 with deltaYaw = +10 gives lr 0", () => {
    const h = started(5);
    h.onMessage(msg({ dx: -146 }));
    h.onYaw(15);
    expect(h.driftX).toBeCloseTo(0, 9);
    expect(h.nudge(0).lr).toBe(0);
  });

  it("ok:false adds nothing and is not fresh", () => {
    const h = started();
    h.onMessage(msg({ dx: 500, ds: 2, ok: false }));
    expect(h.driftX).toBe(0);
    expect(h.driftZ).toBe(0);
    expect(h.staleFor(100)).toBe(Infinity);
    expect(h.nudge(0)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
  });

  it("gives zeros when no message is fresh, and staleFor counts from the last good one", () => {
    const h = started();
    h.onMessage(msg({ dx: 100, ts: 1000 }));
    expect(h.nudge(1500).lr).toBe(10);
    expect(h.nudge(1501)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    expect(h.staleFor(1700)).toBe(700);
  });

  it("start resets the drift", () => {
    const h = started();
    h.onMessage(msg({ dx: 300, ds: 1.2 }));
    h.start(0, 10);
    h.onMessage(msg());
    expect(h.nudge(10)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
  });

  it("wraps the turn across +-180: start 179, yaw -179 is a +2 degree turn", () => {
    const h = started(179);
    h.onYaw(-179);
    expect(h.driftX).toBeCloseTo(-14.6 * 2 * -1, 9);
    h.onYaw(177);
    expect(h.driftX).toBeCloseTo(-14.6 * -2 * -1, 9);
  });

  it("ages a message by its own frame time: 450 ms old on arrival gives nudges for at most 50 ms more", () => {
    const h = started();
    h.onMessage(msg({ dx: 100, ts: 550 }));
    expect(h.staleFor(1000)).toBe(450);
    expect(h.nudge(1050).lr).toBe(10);
    expect(h.nudge(1051)).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
  });

  it("one huge message moves the hold point by at most the cap (200 px, ln 0.1), either way", () => {
    const h = started();
    h.onMessage(msg({ dx: 1e6, ds: 1e6 }));
    expect(h.driftX).toBe(200);
    expect(h.driftZ).toBeCloseTo(0.1, 12);
    h.onMessage(msg({ dx: -1e9, ds: 1e-9 }));
    expect(h.driftX).toBe(0);
    expect(h.driftZ).toBeCloseTo(0, 12);
    h.onMessage(msg({ dx: -150, ds: 1 }));
    expect(h.driftX).toBe(-150);
  });
});
