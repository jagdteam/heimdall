import type { LinkMonitorOptions, LinkStatus } from "./link";
import type { RcLoopOptions } from "./rc-loop";
import type { TelloState } from "./state";

/** Where the flight session is in its life: the phases the state machine moves through ("lost" is only ever shown, never stored). */
export type Phase = "idle" | "connecting" | "sdk" | "takingoff" | "flying" | "landing" | "lost";

/** Tuning knobs for a session; every field is optional and falls back to TELLO_DEFAULTS or the value noted. */
export interface SessionOptions {
  commandPort?: number;
  statePort?: number;
  keepaliveMs?: number;
  link?: LinkMonitorOptions;
  rc?: Omit<RcLoopOptions, "port">;
  minGapMs?: number;
  /** Land with no reply for this long may be retried by the pilot (default 4000). */
  landRetryAfterMs?: number;
  /** A takeoff with no reply for this long, with a fresh state showing h > 0, counts as flying (default 8000). */
  takeoffStuckMs?: number;
  /** State `time` frozen this long while flying or landing means the motors stopped (default 2500). */
  motorStopMs?: number;
}

/** What a session tells its listeners about, keyed by event name. */
export interface SessionEvents {
  phase: Phase;
  state: TelloState;
  link: LinkStatus;
  /** The motors stopped during flight or landing: "emergency" if an emergency was pending, "landed" if a land was sent, else "crash". */
  motorsStopped: { reason: "crash" | "emergency" | "landed" };
}
