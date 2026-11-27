import { DEAD_LN, DEAD_PX, KF_FB, KP_LR, MAX_NUDGE, MAX_STEP_LN, MAX_STEP_PX, PX_PER_YAW_DEG, STALE_MS } from "./hold-constants";
import type { TrackerMessage } from "./tracker-types";

/** The four assist stick values Hold asks for. */
export interface Nudge {
  lr: number;
  fb: number;
  ud: number;
  yaw: number;
}

const ZERO: Nudge = { lr: 0, fb: 0, ud: 0, yaw: 0 };

/** Round, clamp to the nudge limit, and turn -0 into 0. */
function limit(v: number): number {
  return Math.max(-MAX_NUDGE, Math.min(MAX_NUDGE, Math.round(v))) + 0;
}

/** A turn in degrees brought into [-180, 180), so a step across the +-180 seam is the short way round. */
function wrapDeg(d: number): number {
  return ((((d + 180) % 360) + 360) % 360) - 180;
}

/**
 * The maths of Hold: adds up the picture's drift since Hold went on and turns it into small stick nudges.
 * Pure: no I/O and no clock of its own (the time is passed in).
 */
export class HoldController {
  private x = 0;
  private z = 0;
  private yawAtStart = 0;
  private yaw = 0;
  private freshAt: number | null = null;

  /** Begin a hold: forget the old drift and remember the heading. */
  start(yawDeg: number, nowMs: number): void {
    this.x = 0;
    this.z = 0;
    this.yawAtStart = yawDeg;
    this.yaw = yawDeg;
    this.freshAt = null;
    void nowMs;
  }

  /** A tracker message: a read frame adds its shift and scale and counts as fresh from its own frame time (msg.ts); an unread frame does neither. */
  onMessage(msg: TrackerMessage): void {
    if (!msg.ok) return;
    this.x += Math.max(-MAX_STEP_PX, Math.min(MAX_STEP_PX, msg.dx));
    this.z += Math.max(-MAX_STEP_LN, Math.min(MAX_STEP_LN, Math.log(msg.ds)));
    this.freshAt = msg.ts;
  }

  /** The drone's current heading in degrees. */
  onYaw(yawDeg: number): void {
    this.yaw = yawDeg;
  }

  /** Sideways drift in pixels with the turn taken out. */
  get driftX(): number {
    return this.x - PX_PER_YAW_DEG * wrapDeg(this.yaw - this.yawAtStart);
  }

  /** The scale drift as ln(scale). */
  get driftZ(): number {
    return this.z;
  }

  /** Milliseconds since the last fresh message; Infinity if there has been none. */
  staleFor(nowMs: number): number {
    return this.freshAt === null ? Infinity : nowMs - this.freshAt;
  }

  /** The nudge for now: all zeros without a fresh message, otherwise a proportional push against the drift. */
  nudge(nowMs: number): Nudge {
    if (this.staleFor(nowMs) > STALE_MS) return { ...ZERO };
    const x = this.driftX;
    const lr = Math.abs(x) < DEAD_PX ? 0 : limit(KP_LR * x);
    const fb = Math.abs(this.z) < DEAD_LN ? 0 : limit(-KF_FB * this.z);
    return { lr, fb, ud: 0, yaw: 0 };
  }
}
