import { ControllerActions } from "./controller-act";
import type { ActionResult, ControllerOptions, HoldInfo, HoldSource, HoldWhy, Snapshot } from "./controller-types";
import { OFF_AFTER_MS, STALE_MS } from "./hold-constants";
import { HoldController } from "./hold-controller";

/** How often Hold checks that the camera messages are still coming, in ms. */
const HOLD_CHECK_MS = 100;

/**
 * The flight controller's Hold mode: while on and the pilot's sticks rest, small rc nudges push the camera
 * picture back where it was. Hold sends nothing itself: its nudges go to the session's assist sticks, and
 * the rc loop sends them (the pilot's sticks always win there).
 */
export class ControllerHold extends ControllerActions {
  private readonly holdMath = new HoldController();
  private holding = false;
  private holdStartedAt = 0;
  private holdTimer: ReturnType<typeof setInterval> | undefined;
  private holdShown: string | null = null;
  private lastNudgeKey = "";
  private unsubTracker: (() => void) | undefined;

  /** Keep the options; listen to the tracker's accepted messages (they only matter while Hold is on). */
  constructor(opts: ControllerOptions, onSnapshot: (s: Snapshot) => void) {
    super(opts, onSnapshot);
    this.unsubTracker = this.opts.tracker?.onMessage((m) => {
      if (!this.holding) return;
      this.holdMath.onMessage(m);
      this.pushNudge();
    });
  }

  /** What the Hold button shows: unavailable with the reason, off, holding, or holding with no fresh camera message. */
  protected override holdInfo(): HoldInfo {
    if (this.holding) {
      return { state: this.holdMath.staleFor(Date.now()) > STALE_MS ? "no-camera" : "holding", reason: null };
    }
    const tracker = this.opts.tracker;
    if (!tracker) return { state: "unavailable", reason: "No tracker is set up" };
    if (!tracker.available) return { state: "unavailable", reason: `Tracker unavailable: ${tracker.reason ?? "not running"}` };
    if (this.session?.basePhase !== "flying") return { state: "unavailable", reason: "Hold works only while flying" };
    if (this.session.link === "lost") return { state: "unavailable", reason: "The drone link is lost" };
    if (this.latest?.yaw === undefined) return { state: "unavailable", reason: "No heading from the drone yet" };
    return { state: "off", reason: null };
  }

  /** Turn Hold on or off from the button, the pad or the key. On only while flying and with the tracker available. */
  toggleHold(source: HoldSource): ActionResult {
    if (this.holding) {
      this.holdOff(source);
      return { ok: true };
    }
    const info = this.holdInfo();
    if (info.state !== "off") return { ok: false, message: info.reason ?? "Hold is not available" };
    this.holding = true;
    const now = Date.now();
    this.holdStartedAt = now;
    this.holdMath.start(this.latest!.yaw!, now);
    this.holdTimer = setInterval(() => this.checkHold(), HOLD_CHECK_MS);
    this.holdShown = this.holdInfo().state;
    this.lastNudgeKey = "";
    this.opts.recorder?.record({ type: "hold", on: true, why: source });
    this.addLog("Hold on");
    return { ok: true };
  }

  /** Turn Hold off and say why: clears the assist sticks, logs it, tells the UI. Does nothing when Hold is off. */
  protected override holdOff(why: HoldWhy): void {
    if (!this.holding) return;
    this.holding = false;
    clearInterval(this.holdTimer);
    this.holdTimer = undefined;
    this.session?.setAssist(null);
    this.opts.recorder?.record({ type: "hold", on: false, why });
    this.addLog(`Hold off (${why})`);
  }

  /** Cancel Hold when the pilot touches any stick (any axis not 0). Call before forwarding the sticks. */
  protected cancelHoldOnSticks(s: { lr: number; fb: number; ud: number; yaw: number }): void {
    if (!this.holding) return;
    if ([s.lr, s.fb, s.ud, s.yaw].some((v) => v !== 0)) this.holdOff("stick");
  }

  /** A state packet arrived: note the heading and send a fresh nudge. */
  protected holdOnState(yaw: number | undefined): void {
    if (!this.holding) return;
    if (yaw !== undefined) this.holdMath.onYaw(yaw);
    this.pushNudge();
  }

  /** Stop listening to the tracker and turn Hold off (the controller is closing). */
  protected holdShutdown(): void {
    this.holdOff("phase");
    this.unsubTracker?.();
    this.unsubTracker = undefined;
  }

  /** Give the session the nudge for now. */
  private pushNudge(): void {
    const n = this.holdMath.nudge(Date.now());
    this.session?.setAssist(n);
    // one line per change of the nudge (not per packet), so the log stays readable
    const key = `${n.lr} ${n.fb}`;
    if (key === this.lastNudgeKey) return;
    this.lastNudgeKey = key;
    this.addLog(`Hold nudge lr ${n.lr} fb ${n.fb} (driftX ${this.holdMath.driftX.toFixed(1)} px, driftZ ${this.holdMath.driftZ.toFixed(3)})`);
  }

  /** Every 100 ms while holding: off after 2 s without a fresh message; show a change between Holding and No camera. */
  private checkHold(): void {
    const now = Date.now();
    const since = Math.min(this.holdMath.staleFor(now), now - this.holdStartedAt);
    if (since > OFF_AFTER_MS) {
      this.holdOff("camera");
      return;
    }
    const shown = this.holdInfo().state;
    if (shown !== this.holdShown) {
      this.holdShown = shown;
      this.emit();
    }
  }
}
