import { describe, expect, it } from "vitest";
import { HomeController } from "../src/main/home-controller";
import {
  APPROACH_FB,
  APPROACH_MAX_MS,
  CLOSE_MS,
  CENTRED_MS,
  DEFAULT_LAND_DS,
  FACE_MAX_MS,
  FACE_MIN_YAW,
  FACE_TOL_DEG,
  LOOK_MS,
  LOST_HOVER_MS,
  MAX_NUDGE,
  MAX_STEPS,
  SEARCH_YAW,
  SETTLE_MS,
  SMOOTH_N,
  STALE_MS,
  TURN_MS,
} from "../src/main/home-constants";
import type { TrackerMessage } from "../src/main/tracker-types";

const beacon = (ts: number, o: Partial<TrackerMessage> = {}): TrackerMessage => ({ seq: ts, ts, dx: 0, dy: 0, ds: 20, ok: true, ...o });

/** Feed n beacon readings 10 ms apart from time from, all with the same fields. Returns the time of the last one. */
function feed(h: HomeController, from: number, n: number, o: Partial<TrackerMessage>): number {
  let t = from;
  for (let i = 0; i < n; i++) {
    t = from + i * 10;
    h.onBeacon(beacon(t, o));
  }
  return t;
}

/** Every output stays inside the nudge limit. */
function inLimit(h: HomeController, now: number): void {
  const n = h.tick(now).nudge;
  for (const v of [n.lr, n.ud, n.yaw]) expect(Math.abs(v)).toBeLessThanOrEqual(MAX_NUDGE);
  expect(Math.abs(n.fb)).toBeLessThanOrEqual(APPROACH_FB);
}

describe("HomeController", () => {
  it("with no takeoff heading it looks first, then turns right for TURN_MS, then looks again", () => {
    const h = new HomeController();
    h.start(0, null);
    const first = h.tick(0);
    expect(first.step).toBe("search-look");
    expect(first.nudge).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    const turn = h.tick(LOOK_MS);
    expect(turn.step).toBe("search-turn");
    expect(turn.nudge.yaw).toBe(SEARCH_YAW);
    expect(h.tick(LOOK_MS + TURN_MS - 1).step).toBe("search-turn");
    expect(h.tick(LOOK_MS + TURN_MS).step).toBe("search-look");
  });

  it("with a takeoff heading it turns the short way to it, then looks", () => {
    const h = new HomeController();
    h.onYaw(90);
    h.start(0, null, 0);
    const r = h.tick(0);
    expect(r.step).toBe("face");
    expect(r.nudge.yaw).toBe(-MAX_NUDGE); // 90 degrees right of home: turn left, capped
    h.onYaw(-170);
    const h2 = new HomeController();
    h2.onYaw(-170);
    h2.start(0, null, 170); // 20 degrees apart across the +-180 seam: turn left, not right the long way
    expect(h2.tick(0).nudge.yaw).toBeLessThan(0);
    h.onYaw(FACE_TOL_DEG - 1);
    const look = h.tick(100);
    expect(look.step).toBe("search-look");
    expect(look.nudge.yaw).toBe(0);
  });

  it("a small heading error still turns at FACE_MIN_YAW so the drone actually moves", () => {
    const h = new HomeController();
    h.onYaw(FACE_TOL_DEG + 2);
    h.start(0, null, 0);
    expect(h.tick(0).nudge.yaw).toBe(-FACE_MIN_YAW);
  });

  it("facing gives up after FACE_MAX_MS and looks anyway, and with no heading from the drone it looks at once", () => {
    const h = new HomeController();
    h.onYaw(120);
    h.start(0, null, 0);
    expect(h.tick(FACE_MAX_MS - 1).step).toBe("face");
    expect(h.tick(FACE_MAX_MS).step).toBe("search-look");
    const blind = new HomeController();
    blind.start(0, null, 0);
    expect(blind.tick(0).step).toBe("search-look");
  });

  it("a fresh beacon seen while looking (after the settle time) switches to centre", () => {
    const h = new HomeController();
    h.start(0, null);
    h.onBeacon(beacon(10)); // too soon after the turn: video lag
    expect(h.tick(20).step).toBe("search-look");
    h.onBeacon(beacon(SETTLE_MS + 10, { dx: 100 }));
    const r = h.tick(SETTLE_MS + 20);
    expect(r.step).toBe("centre");
  });

  it("a beacon message with ok false is ignored", () => {
    const h = new HomeController();
    h.start(0, null);
    h.onBeacon(beacon(SETTLE_MS + 10, { ok: false }));
    expect(h.tick(SETTLE_MS + 20).step).toBe("search-look");
  });

  it("gives up after a full circle of steps with no beacon", () => {
    const h = new HomeController();
    h.start(0, null);
    let t = 0;
    let last = h.tick(t);
    for (let i = 0; i < MAX_STEPS * 4 && !last.giveUp; i++) {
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
    h.onBeacon(beacon(SETTLE_MS + 10, { dx }));
    h.tick(SETTLE_MS + 20);
    return h;
  }

  it("centre turns toward the beacon, capped at the limit", () => {
    const t = SETTLE_MS + 30;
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
    const t0 = SETTLE_MS + 30;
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
    let t = SETTLE_MS + 10;
    h.onBeacon(beacon(t));
    h.tick(t);
    t += CENTRED_MS;
    h.onBeacon(beacon(t));
    h.tick(t);
    return { h, t };
  }

  it("approach flies forward while ds is under the target, and lands after CLOSE_MS at the target", () => {
    const { h, t } = approaching(40);
    const r = h.tick(feed(h, t + 100, SMOOTH_N, { ds: 30 }));
    expect(r.step).toBe("approach");
    expect(r.nudge.fb).toBe(APPROACH_FB);
    expect(h.tick(feed(h, t + 200, SMOOTH_N, { ds: 41 })).nudge.fb).toBe(0);
    const land = h.tick(feed(h, t + 200 + CLOSE_MS, SMOOTH_N, { ds: 42 }));
    expect(land.step).toBe("landing");
    expect(land.land).toBe(true);
    // land is asked for once only
    expect(h.tick(t + 300 + CLOSE_MS).land).toBe(false);
  });

  it("with no Set home target, approach uses DEFAULT_LAND_DS", () => {
    const { h, t } = approaching(null);
    expect(h.tick(feed(h, t + 100, SMOOTH_N, { ds: DEFAULT_LAND_DS - 1 })).nudge.fb).toBe(APPROACH_FB);
    expect(h.tick(feed(h, t + 200, SMOOTH_N, { ds: DEFAULT_LAND_DS })).nudge.fb).toBe(0);
  });

  it("one wild reading among steady ones does not flip the turn", () => {
    const h = centring(100);
    const t = feed(h, SETTLE_MS + 30, SMOOTH_N - 2, { dx: 100 });
    h.onBeacon(beacon(t + 10, { dx: -400 }));
    expect(h.tick(t + 10).nudge.yaw).toBeGreaterThan(0);
  });

  it("the median board size decides landing", () => {
    const { h, t } = approaching(40);
    // the two older readings (ds 20) plus one big one: the newest is over the target but the median is not
    h.onBeacon(beacon(t + 100, { ds: 50 }));
    expect(h.tick(t + 100).nudge.fb).toBe(APPROACH_FB);
    h.onBeacon(beacon(t + 100 + CLOSE_MS, { ds: 50 }));
    const still = h.tick(t + 100 + CLOSE_MS);
    expect(still.step).toBe("approach");
    expect(still.land).toBe(false);
    // enough big readings to move the median over the target, held for CLOSE_MS
    const t2 = feed(h, t + 200 + CLOSE_MS, SMOOTH_N, { ds: 50 });
    expect(h.tick(t2).step).toBe("approach");
    const t3 = feed(h, t2 + CLOSE_MS, SMOOTH_N, { ds: 50 });
    const land = h.tick(t3);
    expect(land.step).toBe("landing");
    expect(land.land).toBe(true);
  });

  it("readings from before the settle do not count", () => {
    const h = new HomeController();
    h.start(0, null);
    h.tick(LOOK_MS); // now turning
    feed(h, LOOK_MS + 100, 3, { dx: 300 }); // taken while the drone was still turning
    const look = LOOK_MS + TURN_MS;
    expect(h.tick(look).step).toBe("search-look");
    const t = look + SETTLE_MS + 10;
    h.onBeacon(beacon(t, { dx: -100 }));
    const r = h.tick(t + 10);
    expect(r.step).toBe("centre");
    expect(r.nudge.yaw).toBeLessThan(0); // the old +300 readings are left out of the median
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

  it("knows the median fresh board size for Set home, and none when stale", () => {
    const h = new HomeController();
    expect(h.freshDs(0)).toBeNull();
    h.onBeacon(beacon(100, { ds: 55 }));
    expect(h.freshDs(200)).toBe(55);
    expect(h.freshDs(100 + STALE_MS + 1)).toBeNull();
    h.onBeacon(beacon(5000, { ds: 1 }));
    expect(h.freshDs(5000)).toBeNull(); // no board size to keep
  });

  it("freshDs is the median of the fresh readings with ds above 1", () => {
    const h = new HomeController();
    h.onBeacon(beacon(0, { ds: 500 })); // stale by then
    h.onBeacon(beacon(2000, { ds: 1 })); // too small to count
    h.onBeacon(beacon(2010, { ds: 50 }));
    h.onBeacon(beacon(2020, { ds: 90 }));
    h.onBeacon(beacon(2030, { ds: 60 }));
    expect(h.freshDs(2100)).toBe(60);
    h.onBeacon(beacon(2040, { ds: 70 }));
    expect(h.freshDs(2100)).toBe(65); // even count: the mean of the middle two
  });
});
