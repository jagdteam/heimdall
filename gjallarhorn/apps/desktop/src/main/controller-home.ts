import { ControllerHold } from "./controller-hold";
import type { ActionResult, ControllerOptions, HoldSource, HoldWhy, HomeInfo, HomeWhy, Snapshot } from "./controller-types";
import { HomeController, type HomeStep } from "./home-controller";
import { FACE_TAKEOFF_HEADING } from "./home-constants";

/** How often Home mode steps its maths and sends fresh sticks, in ms. */
const HOME_TICK_MS = 100;

/**
 * The flight controller's Home mode (HMDL-93): after a hand-flown flight out, turn and look for the node's blinking
 * LEDs, centre them, fly in, and land in front of the node. Like Hold it sends nothing itself: its sticks go to the
 * session's assist sticks and the rc loop sends them, so the pilot's sticks always win. Hold and Home never run together.
 */
export class ControllerHome extends ControllerHold {
  private readonly homeMath = new HomeController();
  private homing = false;
  private homeTimer: ReturnType<typeof setInterval> | undefined;
  private homeTarget: number | null = null;
  private homeStepShown: HomeStep | null = null;
  private unsubBeacon: (() => void) | undefined;
  /** The heading on the ground before takeoff (the pilot takes off facing the node); frozen while airborne. */
  private takeoffYaw: number | null = null;

  /** Keep the options; keep every beacon message (Set home reads the newest even while Home is off). */
  constructor(opts: ControllerOptions, onSnapshot: (s: Snapshot) => void) {
    super(opts, onSnapshot);
    this.unsubBeacon = this.opts.beacon?.onMessage((m) => {
      this.homeMath.onBeacon(m);
      if (this.homing) this.homeStep();
    });
  }

  /** What the Home button shows: unavailable with the reason, off, or the current step; plus the Set home board size. */
  protected override homeInfo(): HomeInfo {
    const target = this.homeTarget;
    if (this.homing) return { state: this.homeMath.current, reason: null, targetDs: target };
    const beacon = this.opts.beacon;
    const why = !beacon
      ? "No beacon finder is set up"
      : !beacon.available
        ? `Beacon finder unavailable: ${beacon.reason ?? "not running"}`
        : this.session?.basePhase !== "flying"
          ? "Home works only while flying"
          : this.session.link === "lost"
            ? "The drone link is lost"
            : null;
    return { state: why ? "unavailable" : "off", reason: why, targetDs: target };
  }

  /** Turn Home on or off from the button, the pad or the key. On only while flying with the beacon finder available. Turns Hold off first. */
  toggleHome(source: HoldSource): ActionResult {
    if (this.homing) {
      this.homeOff(source);
      return { ok: true };
    }
    const info = this.homeInfo();
    if (info.state !== "off") return { ok: false, message: info.reason ?? "Home is not available" };
    super.holdOff("home"); // Hold's own off path only, so Home is not turned off by it
    this.homing = true;
    const faceYaw = FACE_TAKEOFF_HEADING ? this.takeoffYaw : null;
    this.homeMath.start(Date.now(), this.homeTarget, faceYaw);
    this.homeStepShown = null;
    this.homeTimer = setInterval(() => this.homeStep(), HOME_TICK_MS);
    this.opts.recorder?.record({ type: "home", on: true, why: source, targetDs: this.homeTarget });
    const face = faceYaw === null ? "look first" : `face ${faceYaw} deg first`;
    this.addLog(`Home on (${face}, land at board size ${this.homeTarget ?? "default"} px)`);
    this.homeStep();
    return { ok: true };
  }

  /** Keep the board size of the fresh beacon readings (median) as the landing target. Refused without a fresh beacon. */
  setHome(): ActionResult {
    const ds = this.homeMath.freshDs(Date.now());
    if (ds === null) return { ok: false, message: "No fresh beacon to set home from" };
    this.homeTarget = ds;
    this.opts.recorder?.record({ type: "home-set", targetDs: ds });
    this.addLog(`Home set: land at board size ${ds.toFixed(1)} px`);
    return { ok: true };
  }

  /** Turn Home off and say why: clears the assist sticks, logs it, tells the UI. Does nothing when Home is off. */
  protected override homeOff(why: HomeWhy): void {
    if (!this.homing) return;
    this.homing = false;
    clearInterval(this.homeTimer);
    this.homeTimer = undefined;
    this.session?.setAssist(null);
    this.opts.recorder?.record({ type: "home", on: false, why, targetDs: this.homeTarget });
    this.addLog(`Home off (${why})`);
  }

  /** Every way Hold goes off (land, emergency, blur, hidden, link, phase, stick, the pilot's switch) also turns Home off. */
  protected override holdOff(why: HoldWhy): void {
    if (why !== "home") this.homeOff(why);
    super.holdOff(why);
  }

  /** Turning Hold on turns Home off first. */
  override toggleHold(source: HoldSource): ActionResult {
    if (this.homing) this.homeOff("hold");
    return super.toggleHold(source);
  }

  /** Any pilot stick touch cancels Home as well as Hold. */
  protected override cancelHoldOnSticks(s: { lr: number; fb: number; ud: number; yaw: number }): void {
    if (this.homing && [s.lr, s.fb, s.ud, s.yaw].some((v) => v !== 0)) this.homeOff("stick");
    super.cancelHoldOnSticks(s);
  }

  /** A state packet: give Home the heading, and keep the takeoff heading up to date while on the ground. */
  protected override holdOnState(yaw: number | undefined): void {
    if (yaw !== undefined) {
      this.homeMath.onYaw(yaw);
      const b = this.session?.basePhase;
      if (b !== "takingoff" && b !== "flying" && b !== "landing") this.takeoffYaw = yaw;
    }
    super.holdOnState(yaw);
  }

  /** Stop listening to the beacon and turn Home off (the controller is closing). */
  protected override holdShutdown(): void {
    this.homeOff("phase");
    this.unsubBeacon?.();
    this.unsubBeacon = undefined;
    super.holdShutdown();
  }

  /** Land now through the flight controller's own land path; the top of the chain overrides this. */
  protected homeLand(): void {}

  /** One step of Home: send its sticks, log a step change, land or give up when it says so. */
  private homeStep(): void {
    if (!this.homing) return;
    const t = this.homeMath.tick(Date.now());
    if (t.giveUp) {
      this.homeOff(t.step === "approach" || t.step === "check" ? "timeout" : "not-found");
      this.emit();
      return;
    }
    this.session?.setAssist(t.nudge);
    if (t.step !== this.homeStepShown) {
      this.homeStepShown = t.step;
      this.opts.recorder?.record({ type: "home-step", step: t.step });
      this.addLog(`Home: ${t.step}`);
      this.emit();
    }
    if (t.land) {
      this.addLog("Home: at the node, landing");
      this.homeLand();
    }
  }
}
