import {
  APPROACH_FB,
  APPROACH_MAX_MS,
  CENTRE_PX,
  CENTRED_MS,
  CLOSE_MS,
  DEFAULT_LAND_DS,
  K_YAW,
  LOOK_MS,
  LOST_HOVER_MS,
  MAX_NUDGE,
  MAX_STEPS,
  SEARCH_YAW,
  SETTLE_MS,
  STALE_MS,
  TURN_MS,
} from "./home-constants";
import type { Nudge } from "./hold-controller";
import type { TrackerMessage } from "./tracker-types";

/** Where Home mode is: turning to search, holding still to look, centring on the beacon, flying in, hovering after losing it, or landing. */
export type HomeStep = "search-turn" | "search-look" | "centre" | "approach" | "lost" | "landing";

/** One tick's answer: the sticks to send, the step, whether to send land now (once), and whether to give up and hand back. */
export interface HomeTick {
  nudge: Nudge;
  step: HomeStep;
  land: boolean;
  giveUp: boolean;
}

const ZERO: Nudge = { lr: 0, fb: 0, ud: 0, yaw: 0 };

/** Round, clamp to the nudge limit, and turn -0 into 0. */
function limit(v: number): number {
  return Math.max(-MAX_NUDGE, Math.min(MAX_NUDGE, Math.round(v))) + 0;
}

/**
 * The maths of Home mode (HMDL-93): turn in steps and look for the node's blinking LEDs, centre them, fly in until
 * their gap reaches the home size, then ask for a land. Pure: no I/O and no clock of its own (the time is passed in).
 */
export class HomeController {
  private step: HomeStep = "search-turn";
  private stepAt = 0;
  private steps = 0;
  private target = DEFAULT_LAND_DS;
  private last: TrackerMessage | null = null;
  private centredSince: number | null = null;
  private closeSince: number | null = null;
  private approachAt = 0;
  private landSent = false;

  /** Begin a return: forget the old run and start with a search turn. targetDs is the Set home gap, or null for the default. */
  start(nowMs: number, targetDs: number | null): void {
    this.target = targetDs ?? DEFAULT_LAND_DS;
    this.steps = 0;
    this.centredSince = null;
    this.closeSince = null;
    this.landSent = false;
    this.enter("search-turn", nowMs);
  }

  /** A beacon message; only seen ones (ok true) are kept. Kept even while Home is off, so Set home can read it. */
  onBeacon(msg: TrackerMessage): void {
    if (msg.ok) this.last = msg;
  }

  /** The gap of the newest fresh beacon with both LEDs seen, for Set home; null when there is none. */
  freshDs(nowMs: number): number | null {
    const m = this.fresh(nowMs);
    return m && m.ds > 1 ? m.ds : null;
  }

  /** The current step, for the log and the button. */
  get current(): HomeStep {
    return this.step;
  }

  /** The step for now and the sticks to send. Call about every 100 ms and on each beacon message. */
  tick(nowMs: number): HomeTick {
    const seen = this.fresh(nowMs);
    switch (this.step) {
      case "search-turn":
        if (nowMs - this.stepAt >= TURN_MS) {
          this.enter("search-look", nowMs);
          return this.out(ZERO);
        }
        return this.out({ ...ZERO, yaw: SEARCH_YAW });
      case "search-look":
        if (seen && seen.ts >= this.stepAt + SETTLE_MS) {
          this.enter("centre", nowMs);
          return this.centre(seen, nowMs);
        }
        if (nowMs - this.stepAt >= LOOK_MS) {
          this.steps++;
          if (this.steps >= MAX_STEPS) return this.out(ZERO, true);
          this.enter("search-turn", nowMs);
          return this.out({ ...ZERO, yaw: SEARCH_YAW });
        }
        return this.out(ZERO);
      case "centre":
        if (!seen) return this.lose(nowMs);
        return this.centre(seen, nowMs);
      case "approach":
        if (!seen) return this.lose(nowMs);
        return this.approach(seen, nowMs);
      case "lost":
        if (seen && seen.ts >= this.stepAt) {
          this.enter("centre", nowMs);
          return this.centre(seen, nowMs);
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
    return this.last && nowMs - this.last.ts <= STALE_MS ? this.last : null;
  }

  /** Move to a step, noting when. */
  private enter(step: HomeStep, nowMs: number): void {
    this.step = step;
    this.stepAt = nowMs;
    if (step === "centre") this.centredSince = null;
    if (step === "approach") {
      this.approachAt = nowMs;
      this.closeSince = null;
    }
  }

  /** Turn toward the beacon; once it stays centred for CENTRED_MS, start the approach. */
  private centre(m: TrackerMessage, nowMs: number): HomeTick {
    if (Math.abs(m.dx) < CENTRE_PX) {
      this.centredSince ??= nowMs;
      if (nowMs - this.centredSince >= CENTRED_MS) {
        this.enter("approach", nowMs);
        return this.approach(m, nowMs);
      }
      return this.out(ZERO);
    }
    this.centredSince = null;
    return this.out({ ...ZERO, yaw: limit(K_YAW * m.dx) });
  }

  /** Keep centring and fly forward until the LED gap reaches the target for CLOSE_MS, then land; give up if it takes too long. */
  private approach(m: TrackerMessage, nowMs: number): HomeTick {
    if (nowMs - this.approachAt > APPROACH_MAX_MS) return this.out(ZERO, true);
    const yaw = Math.abs(m.dx) < CENTRE_PX / 2 ? 0 : limit(K_YAW * m.dx);
    if (m.ds >= this.target) {
      this.closeSince ??= nowMs;
      if (nowMs - this.closeSince >= CLOSE_MS) {
        this.enter("landing", nowMs);
        this.landSent = true;
        return { nudge: { ...ZERO }, step: "landing", land: true, giveUp: false };
      }
      return this.out({ ...ZERO, yaw });
    }
    this.closeSince = null;
    return this.out({ ...ZERO, yaw, fb: limit(APPROACH_FB) });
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
