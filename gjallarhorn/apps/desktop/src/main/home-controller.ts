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
  K_FACE,
  K_YAW,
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
} from "./home-constants";
import type { Nudge } from "./hold-controller";
import type { TrackerMessage } from "./tracker-types";

/** Where Home mode is: turning back to the takeoff heading, turning to search, holding still to look, centring on the beacon, flying in, hovering after losing it, or landing. */
export type HomeStep = "face" | "search-turn" | "search-look" | "centre" | "check" | "approach" | "lost" | "landing";

/** One tick's answer: the sticks to send, the step, whether to send land now (once), and whether to give up and hand back. */
export interface HomeTick {
  nudge: Nudge;
  step: HomeStep;
  land: boolean;
  giveUp: boolean;
}

/** The smoothed numbers Home steers on: the median dx and the median board size. */
interface Reading {
  dx: number;
  ds: number;
}

const ZERO: Nudge = { lr: 0, fb: 0, ud: 0, yaw: 0 };

/** The middle value of a non-empty list (the mean of the middle two when the count is even). */
function median(v: number[]): number {
  const a = [...v].sort((x, y) => x - y);
  const mid = a.length >> 1;
  const hi = a[mid] ?? 0;
  return a.length % 2 === 1 ? hi : ((a[mid - 1] ?? hi) + hi) / 2;
}

/** An angle difference folded into -180..180, so the turn goes the short way. */
function wrapDeg(d: number): number {
  return ((((d + 180) % 360) + 360) % 360) - 180;
}

/** Round, clamp to the nudge limit, and turn -0 into 0. */
function limit(v: number): number {
  return Math.max(-MAX_NUDGE, Math.min(MAX_NUDGE, Math.round(v))) + 0;
}

/**
 * The maths of Home mode (HMDL-93): turn back to the takeoff heading (the pilot takes off facing the node), look, then turn in steps and look for the node's blinking LEDs, centre them (steering on the median of the last SMOOTH_N readings), check the
 * board size once while still (land at once if already close), then fly in without stopping until it reaches the home size, then ask for a land. Pure: no I/O and no clock of its own (the time is passed in).
 */
export class HomeController {
  private step: HomeStep = "search-turn";
  private stepAt = 0;
  private steps = 0;
  private target = DEFAULT_LAND_DS;
  private recent: TrackerMessage[] = [];
  private minTs = 0;
  private centredSince: number | null = null;
  private faceYaw: number | null = null;
  private yaw: number | null = null;
  private approachAt: number | null = null;
  private closeSince: number | null = null;
  private landSent = false;

  /**
   * Begin a return: forget the old run, turn to faceYaw (the takeoff heading) if given, else look where it points.
   * targetDs is the Set home board size, or null for the default.
   */
  start(nowMs: number, targetDs: number | null, faceYaw: number | null = null): void {
    this.target = targetDs ?? DEFAULT_LAND_DS;
    this.faceYaw = faceYaw;
    this.steps = 0;
    this.centredSince = null;
    this.approachAt = null;
    this.landSent = false;
    this.enter(faceYaw === null ? "search-look" : "face", nowMs);
  }

  /** The drone's current heading in degrees, from its state packets. */
  onYaw(yawDeg: number): void {
    this.yaw = yawDeg;
  }

  /** A beacon message; only seen ones (ok true) are kept. Kept even while Home is off, so Set home can read it. */
  onBeacon(msg: TrackerMessage): void {
    if (!msg.ok) return;
    this.recent.push(msg);
    if (this.recent.length > SMOOTH_N) this.recent.shift();
  }

  /** The board size (median ds of the fresh readings with ds above 1), for Set home; null when there is none. */
  freshDs(nowMs: number): number | null {
    const v = this.recent.filter((m) => nowMs - m.ts <= STALE_MS && m.ds > 1).map((m) => m.ds);
    return v.length > 0 ? median(v) : null;
  }

  /** The current step, for the log and the button. */
  get current(): HomeStep {
    return this.step;
  }

  /** The step for now and the sticks to send. Call about every 100 ms and on each beacon message. */
  tick(nowMs: number): HomeTick {
    const seen = this.fresh(nowMs);
    const s: Reading | null = seen ? (this.smoothed(nowMs) ?? { dx: seen.dx, ds: seen.ds }) : null;
    switch (this.step) {
      case "face": {
        const err = this.faceYaw === null || this.yaw === null ? 0 : wrapDeg(this.faceYaw - this.yaw);
        if (Math.abs(err) <= FACE_TOL_DEG || nowMs - this.stepAt >= FACE_MAX_MS) {
          this.enter("search-look", nowMs);
          return this.out(ZERO);
        }
        const turn = Math.sign(err) * Math.max(FACE_MIN_YAW, Math.abs(K_FACE * err));
        return this.out({ ...ZERO, yaw: limit(turn) });
      }
      case "search-turn":
        if (nowMs - this.stepAt >= TURN_MS) {
          this.enter("search-look", nowMs);
          return this.out(ZERO);
        }
        return this.out({ ...ZERO, yaw: SEARCH_YAW });
      case "search-look":
        if (seen && s && seen.ts >= this.stepAt + SETTLE_MS) {
          this.enter("centre", nowMs);
          return this.centre(s, nowMs);
        }
        if (nowMs - this.stepAt >= LOOK_MS) {
          this.steps++;
          if (this.steps >= MAX_STEPS) return this.out(ZERO, true);
          this.enter("search-turn", nowMs);
          return this.out({ ...ZERO, yaw: SEARCH_YAW });
        }
        return this.out(ZERO);
      case "centre":
        if (!s) return this.lose(nowMs);
        return this.centre(s, nowMs);
      case "check":
        return this.check(nowMs);
      case "approach":
        if (!s) return this.lose(nowMs);
        return this.approach(s, nowMs);
      case "lost":
        if (seen && s && seen.ts >= this.stepAt) {
          this.enter("centre", nowMs);
          return this.centre(s, nowMs);
        }
        if (nowMs - this.stepAt >= LOST_HOVER_MS) {
          this.steps = 0;
          this.enter("search-look", nowMs);
        }
        return this.out(ZERO);
      case "landing": {
        const land = !this.landSent;
        this.landSent = true;
        return { nudge: { ...ZERO }, step: "landing", land, giveUp: false };
      }
    }
  }

  /** The newest seen beacon if it is fresh, else null. */
  private fresh(nowMs: number): TrackerMessage | null {
    const last = this.recent[this.recent.length - 1];
    return last && nowMs - last.ts <= STALE_MS ? last : null;
  }

  /** The median dx and ds of the fresh readings taken after minTs, or null if there are none. */
  private smoothed(nowMs: number): Reading | null {
    const v = this.settled(nowMs);
    if (v.length === 0) return null;
    return { dx: median(v.map((m) => m.dx)), ds: median(v.map((m) => m.ds)) };
  }

  /** Move to a step, noting when. */
  private enter(step: HomeStep, nowMs: number): void {
    this.step = step;
    this.stepAt = nowMs;
    if (step === "search-look" || step === "check") this.minTs = nowMs + SETTLE_MS;
    if (step === "centre") this.centredSince = null;
    if (step === "check") this.approachAt ??= nowMs;
    if (step === "approach") this.closeSince = null;
  }

  /** The fresh readings taken after minTs (once the drone had settled). */
  private settled(nowMs: number): TrackerMessage[] {
    return this.recent.filter((m) => nowMs - m.ts <= STALE_MS && m.ts >= this.minTs);
  }

  /** Turn toward the beacon; once it stays centred for CENTRED_MS, hold still and check. */
  private centre(m: Reading, nowMs: number): HomeTick {
    if (Math.abs(m.dx) < CENTRE_PX) {
      this.centredSince ??= nowMs;
      if (nowMs - this.centredSince >= CENTRED_MS) {
        this.enter("check", nowMs);
        return this.out(ZERO);
      }
      return this.out(ZERO);
    }
    this.centredSince = null;
    return this.out({ ...ZERO, yaw: limit(Math.sign(m.dx) * Math.max(CENTRE_MIN_YAW, Math.abs(K_YAW * m.dx))) });
  }

  /**
   * Hover still and read the board once the drone has settled: land when it looks at least the target size, turn back
   * toward it when it is off centre, else hop forward again. Gives up when the approach takes too long.
   */
  private check(nowMs: number): HomeTick {
    if (this.approachAt !== null && nowMs - this.approachAt > APPROACH_MAX_MS) return this.out(ZERO, true);
    const v = this.settled(nowMs);
    if (v.length >= MIN_CHECK_READINGS) {
      const m: Reading = { dx: median(v.map((r) => r.dx)), ds: median(v.map((r) => r.ds)) };
      if (m.ds >= this.target) {
        this.enter("landing", nowMs);
        this.landSent = true;
        return { nudge: { ...ZERO }, step: "landing", land: true, giveUp: false };
      }
      if (Math.abs(m.dx) >= CENTRE_PX) {
        this.enter("centre", nowMs);
        return this.centre(m, nowMs);
      }
      this.enter("approach", nowMs);
      return this.approach(m, nowMs);
    }
    if (nowMs - this.stepAt >= LOOK_MS) return this.lose(nowMs);
    return this.out(ZERO);
  }

  /**
   * Fly forward without stopping (stops let the Tello drift back, flight 2026-12-01 13:17), turning toward the board when it is
   * off centre; land when the board size stays at the target for CLOSE_MS; give up when the approach takes too long.
   */
  private approach(m: Reading, nowMs: number): HomeTick {
    if (this.approachAt !== null && nowMs - this.approachAt > APPROACH_MAX_MS) return this.out(ZERO, true);
    const yaw = Math.abs(m.dx) < CENTRE_PX ? 0 : limit(Math.sign(m.dx) * Math.max(CENTRE_MIN_YAW, Math.abs(K_YAW * m.dx)));
    if (m.ds >= this.target) {
      this.closeSince ??= nowMs;
      if (nowMs - this.closeSince >= CLOSE_MS) {
        this.enter("landing", nowMs);
        this.landSent = true;
        return { nudge: { ...ZERO }, step: "landing", land: true, giveUp: false };
      }
    } else {
      this.closeSince = null;
    }
    return this.out({ ...ZERO, yaw, fb: APPROACH_FB });
  }

  /** The beacon went stale: hover, and look again after LOST_HOVER_MS. */
  private lose(nowMs: number): HomeTick {
    this.enter("lost", nowMs);
    return this.out(ZERO);
  }

  /** Package a tick for the current step. */
  private out(nudge: Nudge, giveUp = false): HomeTick {
    return { nudge: { ...nudge }, step: this.step, land: false, giveUp };
  }
}
