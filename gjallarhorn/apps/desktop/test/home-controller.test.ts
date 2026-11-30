import { describe, expect, it } from "vitest";
import { HomeController } from "../src/main/home-controller";
import {
  APPROACH_FB,
  APPROACH_MAX_MS,
  CLOSE_MS,
  CENTRED_MS,
  DEFAULT_LAND_DS,
  LOOK_MS,
  LOST_HOVER_MS,
  MAX_NUDGE,
  MAX_STEPS,
  SEARCH_YAW,
  SETTLE_MS,
  STALE_MS,
  TURN_MS,
} from "../src/main/home-constants";
import type { TrackerMessage } from "../src/main/tracker-types";

const beacon = (ts: number, o: Partial<TrackerMessage> = {}): TrackerMessage => ({ seq: ts, ts, dx: 0, dy: 0, ds: 20, ok: true, ...o });

/** Every output stays inside the nudge limit. */
function inLimit(h: HomeController, now: number): void {
  const n = h.tick(now).nudge;
  for (const v of [n.lr, n.fb, n.ud, n.yaw]) expect(Math.abs(v)).toBeLessThanOrEqual(MAX_NUDGE);
}

describe("HomeController", () => {
  it("search turns right for TURN_MS, then holds still for LOOK_MS", () => {
    const h = new HomeController();
    h.start(0, null);
    expect(h.tick(0).nudge.yaw).toBe(SEARCH_YAW);
    expect(h.tick(TURN_MS - 1).step).toBe("search-turn");
    const look = h.tick(TURN_MS);
    expect(look.step).toBe("search-look");
    expect(look.nudge).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    expect(h.tick(TURN_MS + LOOK_MS).step).toBe("search-turn");
  });

  it("a fresh beacon seen while looking (after the settle time) switches to centre", () => {
    const h = new HomeController();
    h.start(0, null);
    h.tick(TURN_MS);
    h.onBeacon(beacon(TURN_MS + 10)); // too soon after the turn: video lag
    expect(h.tick(TURN_MS + 20).step).toBe("search-look");
    h.onBeacon(beacon(TURN_MS + SETTLE_MS + 10, { dx: 100 }));
    const r = h.tick(TURN_MS + SETTLE_MS + 20);
    expect(r.step).toBe("centre");
  });

  it("a beacon message with ok false is ignored", () => {
    const h = new HomeController();
    h.start(0, null);
    h.tick(TURN_MS);
    h.onBeacon(beacon(TURN_MS + SETTLE_MS + 10, { ok: false }));
    expect(h.tick(TURN_MS + SETTLE_MS + 20).step).toBe("search-look");
  });

  it("gives up after a full circle of steps with no beacon", () => {
    const h = new HomeController();
    h.start(0, null);
    let t = 0;
    let last = h.tick(t);
    for (let i = 0; i < MAX_STEPS * 2 + 2 && !last.giveUp; i++) {
      t += Math.min(TURN_MS, LOOK_MS);
      last = h.tick(t);
      inLimit(h, t);
    }
    expect(last.giveUp).toBe(true);
    expect(t).toBeGreaterThanOrEqual(MAX_STEPS * (TURN_MS + LOOK_MS) - Math.max(TURN_MS, LOOK_MS));
  });

  /** A controller already centring on a beacon at time t0 = 1000. */
  function centring(dx: number): HomeController {
    const h = new HomeController();
    h.start(0, null);
    h.tick(TURN_MS);
    h.onBeacon(beacon(TURN_MS + SETTLE_MS + 10, { dx }));
    h.tick(TURN_MS + SETTLE_MS + 20);
    return h;
  }

  it("centre turns toward the beacon, capped at the limit", () => {
    const t = TURN_MS + SETTLE_MS + 30;
    const right = centring(500);
    right.onBeacon(beacon(t, { dx: 500 }));
    expect(right.tick(t).nudge.yaw).toBe(MAX_NUDGE);
    const left = centring(-120);
    left.onBeacon(beacon(t, { dx: -120 }));
    const y = left.tick(t).nudge.yaw;
    expect(y).toBeLessThan(0);
    expect(y).toBeGreaterThanOrEqual(-MAX_NUDGE);
  });

  it("centred for CENTRED_MS moves on to approach", () => {
    const t0 = TURN_MS + SETTLE_MS + 30;
    const h = centring(0);
    h.onBeacon(beacon(t0, { dx: 5 }));
    expect(h.tick(t0).step).toBe("centre");
    h.onBeacon(beacon(t0 + CENTRED_MS, { dx: 5 }));
    expect(h.tick(t0 + CENTRED_MS).step).toBe("approach");
  });

  /** A controller approaching, with the target ds given. Returns it and the time it reached approach. */
  function approaching(target: number | null): { h: HomeController; t: number } {
    const h = new HomeController();
    h.start(0, target);
    h.tick(TURN_MS);
    let t = TURN_MS + SETTLE_MS + 10;
    h.onBeacon(beacon(t));
    h.tick(t);
    t += CENTRED_MS;
    h.onBeacon(beacon(t));
    h.tick(t);
    return { h, t };
  }

  it("approach flies forward while ds is under the target, and lands after CLOSE_MS at the target", () => {
    const { h, t } = approaching(40);
    h.onBeacon(beacon(t + 100, { ds: 30 }));
    const r = h.tick(t + 100);
    expect(r.step).toBe("approach");
    expect(r.nudge.fb).toBe(APPROACH_FB);
    h.onBeacon(beacon(t + 200, { ds: 41 }));
    expect(h.tick(t + 200).nudge.fb).toBe(0);
    h.onBeacon(beacon(t + 200 + CLOSE_MS, { ds: 42 }));
    const land = h.tick(t + 200 + CLOSE_MS);
    expect(land.step).toBe("landing");
    expect(land.land).toBe(true);
    // land is asked for once only
    expect(h.tick(t + 300 + CLOSE_MS).land).toBe(false);
  });

  it("with no Set home target, approach uses DEFAULT_LAND_DS", () => {
    const { h, t } = approaching(null);
    h.onBeacon(beacon(t + 100, { ds: DEFAULT_LAND_DS - 1 }));
    expect(h.tick(t + 100).nudge.fb).toBe(APPROACH_FB);
    h.onBeacon(beacon(t + 200, { ds: DEFAULT_LAND_DS }));
    expect(h.tick(t + 200).nudge.fb).toBe(0);
  });

  it("a stale beacon hovers for LOST_HOVER_MS, then goes back to looking", () => {
    const { h, t } = approaching(40);
    const lost = h.tick(t + STALE_MS + 1);
    expect(lost.step).toBe("lost");
    expect(lost.nudge).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    expect(h.tick(t + STALE_MS + 1 + LOST_HOVER_MS).step).toBe("search-look");
  });

  it("gives up when the approach runs longer than APPROACH_MAX_MS", () => {
    const { h, t } = approaching(1000);
    let r = h.tick(t);
    for (let now = t; now <= t + APPROACH_MAX_MS + 200; now += 100) {
      h.onBeacon(beacon(now, { ds: 10 }));
      r = h.tick(now);
      if (r.giveUp) break;
    }
    expect(r.giveUp).toBe(true);
  });

  it("knows the newest fresh beacon ds for Set home, and none when stale", () => {
    const h = new HomeController();
    expect(h.freshDs(0)).toBeNull();
    h.onBeacon(beacon(100, { ds: 55 }));
    expect(h.freshDs(200)).toBe(55);
    expect(h.freshDs(100 + STALE_MS + 1)).toBeNull();
    h.onBeacon(beacon(5000, { ds: 1 }));
    expect(h.freshDs(5000)).toBeNull(); // one LED only: no gap to keep
  });
});
