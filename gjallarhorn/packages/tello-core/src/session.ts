import { command, read, streamoff, streamon, type TelloCommand } from "./commands";
import { TELLO_DEFAULTS } from "./defaults";
import { FlightController, invalid } from "./flight-controller";
import { LinkMonitor, type LinkStatus } from "./link";
import { MotorMonitor } from "./motor-monitor";
import { PhaseTracker } from "./phase-tracker";
import { CommandQueue, type CommandResult } from "./queue";
import { RcLoop, type Sticks } from "./rc-loop";
import { SessionEmitter } from "./session-emitter";
import type { Phase, SessionEvents, SessionOptions } from "./session-types";
import { parseState, type TelloState } from "./state";
import type { UdpTransport } from "./transport";

export type { Phase, SessionEvents, SessionOptions } from "./session-types";

/** Flight session: owns the queue, rc loop and link monitor, and the phase state machine. */
export class TelloSession {
  private readonly queue: CommandQueue;
  private readonly linkMonitor: LinkMonitor;
  private readonly rcLoop: RcLoop;
  private readonly flight: FlightController;
  private readonly events = new SessionEmitter();
  private readonly motors = new MotorMonitor();
  private readonly phases: PhaseTracker;
  private readonly keepaliveMs: number;
  private readonly unsubState: () => void;
  private video = false;
  private lastState: TelloState | null = null;
  private lastEnqueueAt = 0;
  private keepaliveTimer: ReturnType<typeof setInterval> | undefined;
  /** Bumped by close() so commands still in flight do not touch the phase afterwards. */
  private epoch = 0;
  private closed = false;

  /** Wire the queue, rc loop and link monitor to the transport and start listening for state packets. */
  constructor(
    private readonly transport: UdpTransport,
    opts: SessionOptions = {},
  ) {
    const commandPort = opts.commandPort ?? TELLO_DEFAULTS.commandPort;
    const statePort = opts.statePort ?? TELLO_DEFAULTS.statePort;
    this.keepaliveMs = opts.keepaliveMs ?? TELLO_DEFAULTS.keepaliveMs;
    this.queue = new CommandQueue(transport, { port: commandPort, minGapMs: opts.minGapMs });
    this.linkMonitor = new LinkMonitor(opts.link);
    this.rcLoop = new RcLoop(transport, { port: commandPort, ...opts.rc });
    this.rcLoop.setLinkLost(true); // the link monitor starts as "lost"
    this.phases = new PhaseTracker(
      () => this.linkMonitor.status,
      (phase) => this.events.emit("phase", phase),
    );
    this.flight = new FlightController({
      queue: this.queue,
      rcLoop: this.rcLoop,
      link: this.linkMonitor,
      motors: this.motors,
      phases: this.phases,
      enqueue: (cmd) => this.enqueue(cmd),
      epoch: () => this.epoch,
      height: () => this.height(),
      tof: () => this.tof(),
      motorsStopped: (e) => this.events.emit("motorsStopped", e),
      landRetryAfterMs: opts.landRetryAfterMs ?? 4000,
      takeoffStuckMs: opts.takeoffStuckMs ?? 8000,
      motorStopMs: opts.motorStopMs ?? TELLO_DEFAULTS.motorStopMs,
    });
    this.unsubState = transport.onMessage(statePort, (data) => this.onStatePacket(data));
    this.linkMonitor.onChange((status) => {
      this.rcLoop.setLinkLost(status === "lost");
      this.events.emit("link", status);
      this.phases.recompute();
    });
  }

  /** Handle one state packet: store it, tell listeners, feed the link monitor, then run the safety checks. */
  private onStatePacket(data: Uint8Array): void {
    const st = parseState(data);
    this.lastState = st;
    this.motors.count(st);
    this.events.emit("state", st);
    this.linkMonitor.heartbeat();
    this.flight.checkStuckTakeoff();
    this.flight.checkLandedByState();
    this.flight.checkMotorStop();
  }

  /** Shown phase: "lost" while the link is lost (except idle/connecting). */
  get phase(): Phase {
    return this.phases.shown;
  }

  /** Logical phase, never "lost". */
  get basePhase(): Phase {
    return this.phases.base;
  }

  /** True while a land is deferred until the takeoff finishes. */
  get landPending(): boolean {
    return this.flight.landPending;
  }

  /** Ms since the current land was sent, null if no land is waiting for a reply. */
  get landWaitingMs(): number | null {
    return this.flight.landWaitingMs;
  }

  /** Epoch ms when the current land was sent, null if no land is waiting for a reply. */
  get landSentAtMs(): number | null {
    return this.flight.landSentAtMs;
  }

  /** Bumped whenever the sticks must be re-armed (any entry into flying, a failed emergency). */
  get stickArmEpoch(): number {
    return this.flight.stickArmEpoch;
  }

  /** True once the video stream was switched on (streamon acknowledged). */
  get videoOn(): boolean {
    return this.video;
  }

  /** The latest parsed state packet, or null before the first one. */
  get state(): TelloState | null {
    return this.lastState;
  }

  /** Current link health as judged by the link monitor. */
  get link(): LinkStatus {
    return this.linkMonitor.status;
  }

  /** Subscribe to a session event; returns the function that unsubscribes. */
  on<K extends keyof SessionEvents>(event: K, cb: (v: SessionEvents[K]) => void): () => void {
    return this.events.on(event, cb);
  }

  /** Enter SDK mode ("command"): idle to connecting, then sdk on success or back to idle on failure. */
  async connect(): Promise<CommandResult> {
    if (this.phases.base !== "idle") return this.invalidPhase();
    const epoch = this.epoch;
    this.phases.set("connecting");
    this.linkMonitor.start();
    const r = await this.enqueue(command());
    if (epoch !== this.epoch) return r; // close() ran while we waited
    if (r.ok) {
      this.phases.set("sdk");
      this.startKeepalive();
    } else {
      this.phases.set("idle");
      this.linkMonitor.stop();
    }
    return r;
  }

  /** Switch the video stream on and remember it if the drone said ok. */
  async startVideo(): Promise<CommandResult> {
    if (!this.phases.isActive()) return this.invalidPhase();
    const epoch = this.epoch;
    const r = await this.enqueue(streamon());
    if (r.ok && epoch === this.epoch) this.video = true;
    return r;
  }

  /** Switch the video stream off and remember it if the drone said ok. */
  async stopVideo(): Promise<CommandResult> {
    if (!this.phases.isActive()) return this.invalidPhase();
    const epoch = this.epoch;
    const r = await this.enqueue(streamoff());
    if (r.ok && epoch === this.epoch) this.video = false;
    return r;
  }

  /** Take off; the flight controller picks the next phase from how the takeoff ended. */
  takeoff(): Promise<CommandResult> {
    return this.flight.takeoff();
  }

  /** Land now, or when called during takeoff, wait until the takeoff is over because the Tello ignores land then. */
  land(): Promise<CommandResult> {
    return this.flight.land();
  }

  /** Pilot-initiated retry of a land that got no reply. Sends one new land. */
  retryLand(): Promise<CommandResult> {
    return this.flight.retryLand();
  }

  /** Stop the motors at once. Jumps the queue; a deferred land is cancelled and rc stops right away. */
  emergency(): Promise<CommandResult> {
    return this.flight.emergency();
  }

  /** Send one ordinary command (not rc, land or emergency) if the current phase allows it. */
  async run(cmd: TelloCommand): Promise<CommandResult> {
    if (!cmd.expectsReply) return invalid("use setSticks for rc");
    if (cmd.priority > 0) return invalid("use land() or emergency()");
    if (cmd.kind === "flight") {
      if (this.phases.base !== "flying") return this.invalidPhase();
    } else if (!this.phases.isActive()) {
      return this.invalidPhase();
    }
    return this.enqueue(cmd);
  }

  /** Pass the pilot's stick values to the rc loop, but only while flying. */
  setSticks(s: Sticks): void {
    if (this.phases.base !== "flying") return;
    this.rcLoop.setSticks(s);
  }

  /** Pass assist sticks (small Hold nudges) to the rc loop, only while flying; null clears them. The pilot's sticks win. */
  setAssist(s: Sticks | null): void {
    if (s !== null && this.phases.base !== "flying") return;
    this.rcLoop.setAssist(s);
  }

  /** Shut everything down once (safe to call again) and always end in idle. */
  async close(): Promise<void> {
    if (this.closed) return;
    this.closed = true;
    this.epoch++; // makes every in-flight command ignore its result
    this.flight.cancelPendingLand();
    this.stopKeepalive();
    this.rcLoop.stop();
    this.linkMonitor.stop();
    this.queue.dispose();
    this.unsubState();
    try {
      await this.transport.close();
    } finally {
      this.phases.set("idle");
    }
  }

  /** The refusal result that names the current phase. */
  private invalidPhase(): CommandResult {
    return invalid(`invalid phase: ${this.phases.base}`);
  }

  /** Latest time-of-flight (distance below the drone) in cm, NaN when unknown. */
  private tof(): number {
    const v = this.lastState?.tof;
    return typeof v === "number" ? v : Number.NaN;
  }

  /** Latest reported height in cm, or NaN when unknown. */
  private height(): number {
    const h = this.lastState?.h;
    return typeof h === "number" ? h : Number.NaN;
  }

  /** Queue a command and note the time so the keepalive stays quiet while commands flow. */
  private enqueue(cmd: TelloCommand): Promise<CommandResult> {
    this.lastEnqueueAt = Date.now();
    return this.queue.enqueue(cmd);
  }

  /** Send a harmless battery query when nothing was sent for keepaliveMs, so the drone does not auto-land. */
  private startKeepalive(): void {
    if (this.keepaliveTimer !== undefined) return;
    this.keepaliveTimer = setInterval(() => {
      if (this.queue.inFlight !== null || this.queue.waiting > 0) return;
      if (Date.now() - this.lastEnqueueAt < this.keepaliveMs) return;
      void this.enqueue(read("battery?"));
    }, this.keepaliveMs);
  }

  /** Stop the keepalive timer if it is running. */
  private stopKeepalive(): void {
    if (this.keepaliveTimer !== undefined) {
      clearInterval(this.keepaliveTimer);
      this.keepaliveTimer = undefined;
    }
  }
}
