import { emergency, land, takeoff, type TelloCommand } from "./commands";
import type { LinkMonitor } from "./link";
import type { MotorMonitor } from "./motor-monitor";
import type { PhaseTracker } from "./phase-tracker";
import type { CommandQueue, CommandResult } from "./queue";
import type { RcLoop } from "./rc-loop";
import type { Phase, SessionEvents } from "./session-types";

/** Build the refusal result used when a call is not allowed right now. */
export const invalid = (reply: string): CommandResult => ({ ok: false, reason: "error", reply });

/** Everything the flight controller borrows from the session that owns it. */
export interface FlightDeps {
  queue: CommandQueue;
  rcLoop: RcLoop;
  link: LinkMonitor;
  motors: MotorMonitor;
  phases: PhaseTracker;
  /** Queue a command (and note the time for the keepalive). */
  enqueue: (cmd: TelloCommand) => Promise<CommandResult>;
  /** The session epoch; it changes when the session closes, so late results are ignored. */
  epoch: () => number;
  /** Latest reported height in cm, NaN when unknown. */
  height: () => number;
  /** Tell session listeners the motors stopped. */
  motorsStopped: (e: SessionEvents["motorsStopped"]) => void;
  landRetryAfterMs: number;
  takeoffStuckMs: number;
  motorStopMs: number;
}

/** The takeoff, land and emergency rules of a session: what to send and which phase follows each reply. */
export class FlightController {
  /** A land asked for during takeoff, waiting for the takeoff to finish. */
  private deferredLand: { promise: Promise<CommandResult>; resolve: (r: CommandResult) => void } | null = null;
  private landSentAt: number | null = null;
  private takeoffStartedAt = 0;
  /** Set when a stuck takeoff was released by the session, so takeoff() leaves the phase alone. */
  private takeoffReleased = false;
  private armEpoch = 0;
  private emergencyPending = false;

  /** Keep the session's shared parts; this class owns only the land and emergency bookkeeping. */
  constructor(private readonly d: FlightDeps) {}

  /** The logical phase, shortened for the many checks below. */
  private get base(): Phase {
    return this.d.phases.base;
  }

  /** True while a land is deferred until the takeoff finishes. */
  get landPending(): boolean {
    return this.deferredLand !== null;
  }

  /** Ms since the current land was sent, null if no land is waiting for a reply. */
  get landWaitingMs(): number | null {
    return this.landSentAt === null ? null : Date.now() - this.landSentAt;
  }

  /** Epoch ms when the current land was sent, null if no land is waiting for a reply. */
  get landSentAtMs(): number | null {
    return this.landSentAt;
  }

  /** Bumped whenever the sticks must be re-armed (any entry into flying, a failed emergency). */
  get stickArmEpoch(): number {
    return this.armEpoch;
  }

  /** Forget any waiting land and cancel its caller; used when the session closes. */
  cancelPendingLand(): void {
    this.deferredLand?.resolve({ ok: false, reason: "cancelled" });
    this.deferredLand = null;
    this.landSentAt = null;
  }

  /** Take off from sdk, then pick the next phase from how the takeoff ended (see settleTakeoff). */
  async takeoff(): Promise<CommandResult> {
    if (this.base !== "sdk") return this.invalidPhase();
    if (this.d.link.status === "lost") return invalid("link lost");
    const epoch = this.d.epoch();
    this.takeoffStartedAt = Date.now();
    this.takeoffReleased = false;
    this.d.motors.reset();
    this.d.phases.set("takingoff");
    const r = await this.d.enqueue(takeoff());
    if (epoch !== this.d.epoch()) return r;
    if (this.takeoffReleased) {
      // checkStuckTakeoff() already moved on; it owns the phase
      this.takeoffReleased = false;
      return r;
    }
    this.settleTakeoff(r, epoch);
    return r;
  }

  /** Decide the phase after a takeoff finished: run a waiting land, fly on, or fall back to sdk. */
  private settleTakeoff(r: CommandResult, epoch: number): void {
    const deferred = this.deferredLand;
    if (deferred) {
      this.deferredLand = null;
      if (!r.ok && r.reason === "cancelled") {
        // an emergency pre-empted it; emergency() owns the phase
        deferred.resolve(r);
      } else {
        // ok, timeout or error: the drone may be airborne, so land is safe to send
        if (r.ok) this.d.rcLoop.start();
        void this.runLand(epoch).then(deferred.resolve);
      }
      return;
    }
    if (r.ok) {
      this.enterFlying();
    } else if (r.reason === "cancelled") {
      // an emergency pre-empted it; emergency() owns the phase
    } else if (r.reason === "timeout" && !(this.freshHeight() <= 0)) {
      // h > 0, or no fresh state to say otherwise: assume airborne
      this.enterFlying();
    } else {
      this.d.phases.set("sdk");
    }
  }

  /** Land now, or when called during takeoff, wait until the takeoff is over because the Tello ignores land then. */
  async land(): Promise<CommandResult> {
    if (this.base !== "sdk" && this.base !== "takingoff" && this.base !== "flying") {
      return this.invalidPhase();
    }
    if (this.base === "takingoff") {
      // the Tello ignores land while its takeoff runs: hold the sticks and wait
      if (this.deferredLand) return this.deferredLand.promise;
      this.d.rcLoop.hold(true);
      let resolve!: (r: CommandResult) => void;
      const promise = new Promise<CommandResult>((res) => {
        resolve = res;
      });
      this.deferredLand = { promise, resolve };
      return promise;
    }
    return this.runLand(this.d.epoch());
  }

  /** Pilot-initiated retry of a land that got no reply. Sends one new land. */
  async retryLand(): Promise<CommandResult> {
    if (this.base !== "landing") return this.invalidPhase();
    const waited = this.landWaitingMs;
    if (waited === null || waited < this.d.landRetryAfterMs) return invalid("land retry not yet allowed");
    if (!this.d.queue.cancelInFlight()) return invalid("no land in flight");
    return this.runLand(this.d.epoch());
  }

  /** Send land with the sticks held neutral, then pick the phase from the reply and the last known height. */
  private async runLand(epoch: number): Promise<CommandResult> {
    this.d.phases.set("landing");
    this.d.rcLoop.hold(true);
    this.landSentAt = Date.now();
    const r = await this.d.enqueue(land());
    if (epoch !== this.d.epoch()) return r;
    if (!r.ok && r.reason === "cancelled") {
      // an emergency pre-empted it, or a retry replaced it; the new owner handles the phase
      return r;
    }
    this.landSentAt = null;
    if (this.base !== "landing") return r; // a motor stop already moved the phase on
    if (r.ok) {
      this.d.phases.set("sdk");
      this.d.rcLoop.stop();
    } else if (this.d.height() <= 0) {
      this.d.phases.set("sdk");
      this.d.rcLoop.stop();
    } else {
      // land failed and the drone is still up: give the pilot the sticks back
      this.d.rcLoop.hold(false);
      this.enterFlying();
    }
    return r;
  }

  /** Stop the motors at once. Jumps the queue; a deferred land is cancelled and rc stops right away. */
  async emergency(): Promise<CommandResult> {
    if (this.base === "idle" || this.base === "connecting") return this.invalidPhase();
    const epoch = this.d.epoch();
    const prev = this.base;
    const deferred = this.deferredLand;
    this.deferredLand = null;
    this.landSentAt = null;
    deferred?.resolve({ ok: false, reason: "cancelled" });
    this.d.rcLoop.stop();
    this.emergencyPending = true;
    let r: CommandResult;
    try {
      r = await this.d.enqueue(emergency());
    } finally {
      this.emergencyPending = false;
    }
    if (epoch !== this.d.epoch()) return r;
    this.settleEmergency(r, prev, deferred !== null, epoch);
    return r;
  }

  /** Pick the phase after an emergency reply: sdk if it worked, otherwise resume the land or the flight. */
  private settleEmergency(r: CommandResult, prev: Phase, hadDeferredLand: boolean, epoch: number): void {
    if (r.ok) {
      this.d.phases.set("sdk");
    } else if (hadDeferredLand) {
      // the pilot's land is still wanted: re-arm it and send it now. The takeoff is already
      // cancelled, so there is no ok left to wait for.
      this.armEpoch++;
      this.d.rcLoop.hold(true);
      if (this.freshHeight() > 0) this.d.rcLoop.start();
      void this.runLand(epoch);
    } else if (prev === "takingoff" || prev === "flying" || prev === "landing") {
      this.enterFlying();
    } else {
      this.d.phases.set(prev);
    }
  }

  /** The refusal result that names the current phase. */
  private invalidPhase(): CommandResult {
    return invalid(`invalid phase: ${this.base}`);
  }

  /** Move to flying: restart motor counting, ask the sticks to re-arm, and start the rc loop. */
  private enterFlying(): void {
    this.d.motors.reset();
    this.armEpoch++;
    this.d.phases.set("flying");
    this.d.rcLoop.start();
  }

  /** Height from the latest state while the link is not lost, else NaN. */
  private freshHeight(): number {
    return this.d.link.status === "lost" ? Number.NaN : this.d.height();
  }

  /** A takeoff with no ok for takeoffStuckMs while fresh state shows h > 0: the drone is flying, so the takeoff counts as done. */
  checkStuckTakeoff(): void {
    if (this.base !== "takingoff" || this.d.queue.inFlight?.text !== "takeoff") return;
    if (Date.now() - this.takeoffStartedAt < this.d.takeoffStuckMs) return;
    if (!(this.freshHeight() > 0)) return;
    const epoch = this.d.epoch();
    this.takeoffReleased = true;
    // Done, not cancelled: the drone is up. The real Tello replied after 8.7 s with video on (2026-11-16).
    this.d.queue.resolveInFlight({ ok: true, reply: "confirmed by state" });
    const deferred = this.deferredLand;
    this.deferredLand = null;
    this.enterFlying();
    if (deferred) {
      this.d.rcLoop.hold(true);
      void this.runLand(epoch).then(deferred.resolve);
    }
  }

  /**
   * Flying or landing with `time` frozen for motorStopMs over enough packets: the motors are off.
   * Takeoff is left alone (time may legitimately be 0 then).
   */
  checkMotorStop(): void {
    if (this.base !== "flying" && this.base !== "landing") return;
    if (!this.d.motors.isFrozen(this.d.motorStopMs)) return;
    // a land that was actually sent (base "landing"; a deferred land never is) makes this a landing
    const landing = !this.emergencyPending && this.base === "landing";
    const reason = this.emergencyPending ? "emergency" : landing ? "landed" : "crash";
    this.d.rcLoop.stop();
    this.landSentAt = null;
    const deferred = this.deferredLand;
    this.deferredLand = null;
    deferred?.resolve({ ok: false, reason: "cancelled" });
    if (this.emergencyPending || (landing && this.d.queue.inFlight?.text === "land")) {
      this.d.queue.resolveInFlight({ ok: true, reply: "confirmed by state" });
    } else {
      this.d.queue.cancelInFlight();
    }
    this.d.motors.reset();
    this.d.phases.set("sdk");
    this.d.motorsStopped({ reason });
  }
}
