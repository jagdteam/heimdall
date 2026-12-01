import { describe, expect, it } from "vitest";
import { HomeController } from "../src/main/home-controller";
import {
  APPROACH_FB,
  APPROACH_MAX_MS,
  CENTRE_MIN_YAW,
  CENTRE_PX,
  CENTRED_MS,
  CLOSE_MS,
  DEFAULT_LAND_DS,
  FACE_MAX_MS,
  FACE_MIN_YAW,
  FACE_TOL_DEG,
  LOOK_MS,
  LOST_HOVER_MS,
  MAX_NUDGE,
  MAX_STEPS,
  MIN_CHECK_READINGS,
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

  it("a small offset still turns at CENTRE_MIN_YAW so the Tello actually turns", () => {
    const t = SETTLE_MS + 30;
    const h = centring(CENTRE_PX + 5);
    h.onBeacon(beacon(t, { dx: CENTRE_PX + 5 }));
    expect(h.tick(t).nudge.yaw).toBe(CENTRE_MIN_YAW);
    const l = centring(-(CENTRE_PX + 5));
    l.onBeacon(beacon(t, { dx: -(CENTRE_PX + 5) }));
    expect(l.tick(t).nudge.yaw).toBe(-CENTRE_MIN_YAW);
  });

  it("centred for CENTRED_MS stops to check", () => {
    const t0 = SETTLE_MS + 30;
    const h = centring(0);
    h.onBeacon(beacon(t0, { dx: 5 }));
    expect(h.tick(t0).step).toBe("centre");
    h.onBeacon(beacon(t0 + CENTRED_MS, { dx: 5 }));
    const r = h.tick(t0 + CENTRED_MS);
    expect(r.step).toBe("check");
    expect(r.nudge).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
  });

  /** A controller that has just stopped to check, with the target ds given. Returns it and the time it began checking. */
  function checking(target: number | null): { h: HomeController; t: number } {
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

  it("check waits for the drone to settle, then hops forward while the board looks small", () => {
    const { h, t } = checking(40);
    h.onBeacon(beacon(t + 100, { ds: 50 })); // before the settle: left out
    const wait = h.tick(t + 100);
    expect(wait.step).toBe("check");
    expect(wait.nudge.fb).toBe(0);
    const hop = h.tick(feed(h, t + SETTLE_MS + 10, MIN_CHECK_READINGS, { ds: 30 }));
    expect(hop.step).toBe("approach");
    expect(hop.nudge).toEqual({ lr: 0, fb: APPROACH_FB, ud: 0, yaw: 0 });
  });

  it("after the check it keeps flying forward, and lands when the board size stays at the target for CLOSE_MS", () => {
    const { h, t } = checking(40);
    const s0 = feed(h, t + SETTLE_MS + 10, MIN_CHECK_READINGS, { ds: 30 });
    expect(h.tick(s0).step).toBe("approach");
    const go = h.tick(feed(h, s0 + 1000, SMOOTH_N, { ds: 30 }));
    expect(go.step).toBe("approach");
    expect(go.nudge.fb).toBe(APPROACH_FB);
    const s1 = feed(h, s0 + 2000, SMOOTH_N, { ds: 45 });
    expect(h.tick(s1).nudge.fb).toBe(APPROACH_FB);
    const land = h.tick(feed(h, s1 + CLOSE_MS, SMOOTH_N, { ds: 45 }));
    expect(land.step).toBe("landing");
    expect(land.land).toBe(true);
  });

  it("the approach turns toward a board drifting off centre while flying", () => {
    const { h, t } = checking(40);
    const s0 = feed(h, t + SETTLE_MS + 10, MIN_CHECK_READINGS, { ds: 30 });
    h.tick(s0);
    const r = h.tick(feed(h, s0 + 500, SMOOTH_N, { dx: -100, ds: 30 }));
    expect(r.nudge.yaw).toBeLessThan(0);
    expect(r.nudge.fb).toBe(APPROACH_FB);
  });

  it("lands at once when the settled board size reaches the target, and asks once", () => {
    const { h, t } = checking(40);
    const s = feed(h, t + SETTLE_MS + 10, MIN_CHECK_READINGS, { ds: 41 });
    const land = h.tick(s);
    expect(land.step).toBe("landing");
    expect(land.land).toBe(true);
    expect(h.tick(s + 100).land).toBe(false);
  });

  it("with no Set home target, check uses DEFAULT_LAND_DS", () => {
    const a = checking(null);
    expect(a.h.tick(feed(a.h, a.t + SETTLE_MS + 10, MIN_CHECK_READINGS, { ds: DEFAULT_LAND_DS - 1 })).step).toBe("approach");
    const b = checking(null);
    expect(b.h.tick(feed(b.h, b.t + SETTLE_MS + 10, MIN_CHECK_READINGS, { ds: DEFAULT_LAND_DS })).step).toBe("landing");
  });

  it("one wild reading among steady ones does not flip the turn", () => {
    const h = centring(100);
    const t = feed(h, SETTLE_MS + 30, SMOOTH_N - 2, { dx: 100 });
    h.onBeacon(beacon(t + 10, { dx: -400 }));
    expect(h.tick(t + 10).nudge.yaw).toBeGreaterThan(0);
  });

  it("the median board size decides landing", () => {
    const { h, t } = checking(40);
    const s = feed(h, t + SETTLE_MS + 10, 2, { ds: 30 });
    h.onBeacon(beacon(s + 10, { ds: 50 })); // the newest is over the target, the median is not
    const r = h.tick(s + 10);
    expect(r.step).toBe("approach");
    expect(r.land).toBe(false);
  });

  it("a board off centre at the check turns back toward it", () => {
    const { h, t } = checking(40);
    const r = h.tick(feed(h, t + SETTLE_MS + 10, MIN_CHECK_READINGS, { dx: 100, ds: 30 }));
    expect(r.step).toBe("centre");
    expect(r.nudge.yaw).toBeGreaterThan(0);
    expect(r.nudge.fb).toBe(0);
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

  it("no settled reading within LOOK_MS hovers as lost, then goes back to looking", () => {
    const { h, t } = checking(40);
    const lost = h.tick(t + LOOK_MS);
    expect(lost.step).toBe("lost");
    expect(lost.nudge).toEqual({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    expect(h.tick(t + LOOK_MS + LOST_HOVER_MS).step).toBe("search-look");
  });

  it("gives up when the approach runs longer than APPROACH_MAX_MS", () => {
    const { h, t } = checking(1000);
    let r = h.tick(t);
    for (let now = t; now <= t + APPROACH_MAX_MS + 5000; now += 100) {
      h.onBeacon(beacon(now, { ds: 10 }));
      r = h.tick(now);
      inLimit(h, now);
      if (r.giveUp) break;
    }
    expect(r.giveUp).toBe(true);
    expect(r.step).toBe("approach");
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
