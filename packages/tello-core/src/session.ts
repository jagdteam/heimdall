import { command, emergency, land, read, streamoff, streamon, takeoff, type TelloCommand } from "./commands";
import { TELLO_DEFAULTS } from "./defaults";
import { LinkMonitor, type LinkMonitorOptions, type LinkStatus } from "./link";
import { CommandQueue, type CommandResult } from "./queue";
import { RcLoop, type RcLoopOptions, type Sticks } from "./rc-loop";
import { parseState, type TelloState } from "./state";
import type { UdpTransport } from "./transport";

export type Phase = "idle" | "connecting" | "sdk" | "takingoff" | "flying" | "landing" | "lost";

export interface SessionOptions {
  commandPort?: number;
  statePort?: number;
  keepaliveMs?: number;
  link?: LinkMonitorOptions;
  rc?: Omit<RcLoopOptions, "port">;
  minGapMs?: number;
  /** Land with no reply for this long may be retried by the pilot (default 4000). */
  landRetryAfterMs?: number;
}

export interface SessionEvents {
  phase: Phase;
  state: TelloState;
  link: LinkStatus;
}

type Listeners = { [K in keyof SessionEvents]: Set<(v: SessionEvents[K]) => void> };

const invalid = (reply: string): CommandResult => ({ ok: false, reason: "error", reply });

/** Flight session: owns the queue, rc loop and link monitor, and the phase state machine. */
export class TelloSession {
  private readonly queue: CommandQueue;
  private readonly linkMonitor: LinkMonitor;
  private readonly rcLoop: RcLoop;
  private readonly keepaliveMs: number;
  private readonly unsubState: () => void;
  private readonly listeners: Listeners = { phase: new Set(), state: new Set(), link: new Set() };
  private base: Phase = "idle";
  private shown: Phase = "idle";
  private video = false;
  private lastState: TelloState | null = null;
  private lastEnqueueAt = 0;
  private keepaliveTimer: ReturnType<typeof setInterval> | undefined;
  /** Bumped by close() so commands still in flight do not touch the phase afterwards. */
  private epoch = 0;
  private closed = false;
  private readonly landRetryAfterMs: number;
  /** A land asked for during takeoff, waiting for the takeoff to finish. */
  private deferredLand: { promise: Promise<CommandResult>; resolve: (r: CommandResult) => void } | null = null;
  private landSentAt: number | null = null;

  constructor(
    private readonly transport: UdpTransport,
    opts: SessionOptions = {},
  ) {
    const commandPort = opts.commandPort ?? TELLO_DEFAULTS.commandPort;
    const statePort = opts.statePort ?? TELLO_DEFAULTS.statePort;
    this.keepaliveMs = opts.keepaliveMs ?? TELLO_DEFAULTS.keepaliveMs;
    this.landRetryAfterMs = opts.landRetryAfterMs ?? 4000;
    this.queue = new CommandQueue(transport, { port: commandPort, minGapMs: opts.minGapMs });
    this.linkMonitor = new LinkMonitor(opts.link);
    this.rcLoop = new RcLoop(transport, { port: commandPort, ...opts.rc });
    this.rcLoop.setLinkLost(true); // the link monitor starts as "lost"
    this.unsubState = transport.onMessage(statePort, (data) => {
      const st = parseState(data);
      this.lastState = st;
      this.emit("state", st);
      this.linkMonitor.heartbeat();
    });
    this.linkMonitor.onChange((status) => {
      this.rcLoop.setLinkLost(status === "lost");
      this.emit("link", status);
      this.recompute();
    });
  }

  /** Shown phase: "lost" while the link is lost (except idle/connecting). */
  get phase(): Phase {
    return this.shown;
  }

  /** Logical phase, never "lost". */
  get basePhase(): Phase {
    return this.base;
  }

  /** True while a land is deferred until the takeoff finishes. */
  get landPending(): boolean {
    return this.deferredLand !== null;
  }

  /** Ms since the current land was sent, null if no land is waiting for a reply. */
  get landWaitingMs(): number | null {
    return this.landSentAt === null ? null : Date.now() - this.landSentAt;
  }

  get videoOn(): boolean {
    return this.video;
  }

  get state(): TelloState | null {
    return this.lastState;
  }

  get link(): LinkStatus {
    return this.linkMonitor.status;
  }

  on<K extends keyof SessionEvents>(event: K, cb: (v: SessionEvents[K]) => void): () => void {
    const set = this.listeners[event] as Set<(v: SessionEvents[K]) => void>;
    set.add(cb);
    return () => {
      set.delete(cb);
    };
  }

  async connect(): Promise<CommandResult> {
    if (this.base !== "idle") return this.invalidPhase();
    const epoch = this.epoch;
    this.setBase("connecting");
    this.linkMonitor.start();
    const r = await this.enqueue(command());
    if (epoch !== this.epoch) return r;
    if (r.ok) {
      this.setBase("sdk");
      this.startKeepalive();
    } else {
      this.setBase("idle");
      this.linkMonitor.stop();
    }
    return r;
  }

  async startVideo(): Promise<CommandResult> {
    if (!this.videoPhase()) return this.invalidPhase();
    const epoch = this.epoch;
    const r = await this.enqueue(streamon());
    if (r.ok && epoch === this.epoch) this.video = true;
    return r;
  }

  async stopVideo(): Promise<CommandResult> {
    if (!this.videoPhase()) return this.invalidPhase();
    const epoch = this.epoch;
    const r = await this.enqueue(streamoff());
    if (r.ok && epoch === this.epoch) this.video = false;
    return r;
  }

  async takeoff(): Promise<CommandResult> {
    if (this.base !== "sdk") return this.invalidPhase();
    if (this.linkMonitor.status === "lost") return invalid("link lost");
    const epoch = this.epoch;
    this.setBase("takingoff");
    const r = await this.enqueue(takeoff());
    if (epoch !== this.epoch) return r;
    const deferred = this.deferredLand;
    if (deferred) {
      this.deferredLand = null;
      if (!r.ok && r.reason === "cancelled") {
        // an emergency pre-empted it; emergency() owns the phase
        deferred.resolve(r);
      } else {
        // ok, timeout or error: the drone may be airborne, so land is safe to send
        if (r.ok) this.rcLoop.start();
        void this.runLand(epoch).then(deferred.resolve);
      }
      return r;
    }
    if (r.ok) {
      this.setBase("flying");
      this.rcLoop.start();
    } else if (r.reason === "cancelled") {
      // an emergency pre-empted it; emergency() owns the phase
    } else if (r.reason === "timeout" && this.height() > 0) {
      this.setBase("flying");
      this.rcLoop.start();
    } else {
      this.setBase("sdk");
    }
    return r;
  }

  async land(): Promise<CommandResult> {
    if (this.base !== "sdk" && this.base !== "takingoff" && this.base !== "flying") {
      return this.invalidPhase();
    }
    if (this.base === "takingoff") {
      // the Tello ignores land while its takeoff runs: hold the sticks and wait
      if (this.deferredLand) return this.deferredLand.promise;
      this.rcLoop.hold(true);
      let resolve!: (r: CommandResult) => void;
      const promise = new Promise<CommandResult>((res) => {
        resolve = res;
      });
      this.deferredLand = { promise, resolve };
      return promise;
    }
    return this.runLand(this.epoch);
  }

  /** Pilot-initiated retry of a land that got no reply. Sends one new land. */
  async retryLand(): Promise<CommandResult> {
    if (this.base !== "landing") return this.invalidPhase();
    const waited = this.landWaitingMs;
    if (waited === null || waited < this.landRetryAfterMs) return invalid("land retry not yet allowed");
    if (!this.queue.cancelInFlight()) return invalid("no land in flight");
    return this.runLand(this.epoch);
  }

  private async runLand(epoch: number): Promise<CommandResult> {
    this.setBase("landing");
    this.rcLoop.hold(true);
    this.landSentAt = Date.now();
    const r = await this.enqueue(land());
    if (epoch !== this.epoch) return r;
    if (!r.ok && r.reason === "cancelled") {
      // an emergency pre-empted it, or a retry replaced it; the new owner handles the phase
      return r;
    }
    this.landSentAt = null;
    if (r.ok) {
      this.setBase("sdk");
      this.rcLoop.stop();
    } else if (this.height() <= 0) {
      this.setBase("sdk");
      this.rcLoop.stop();
    } else {
      this.setBase("flying");
      this.rcLoop.hold(false);
      this.rcLoop.start();
    }
    return r;
  }

  async emergency(): Promise<CommandResult> {
    if (this.base === "idle" || this.base === "connecting") return this.invalidPhase();
    const epoch = this.epoch;
    const prev = this.base;
    const deferred = this.deferredLand;
    this.deferredLand = null;
    this.landSentAt = null;
    deferred?.resolve({ ok: false, reason: "cancelled" });
    this.rcLoop.stop();
    const r = await this.enqueue(emergency());
    if (epoch !== this.epoch) return r;
    if (r.ok) {
      this.setBase("sdk");
    } else if (prev === "takingoff" || prev === "flying" || prev === "landing") {
      this.setBase("flying");
      this.rcLoop.start();
    } else {
      this.setBase(prev);
    }
    return r;
  }

  async run(cmd: TelloCommand): Promise<CommandResult> {
    if (!cmd.expectsReply) return invalid("use setSticks for rc");
    if (cmd.priority > 0) return invalid("use land() or emergency()");
    if (cmd.kind === "flight") {
      if (this.base !== "flying") return this.invalidPhase();
    } else if (!this.videoPhase()) {
      return this.invalidPhase();
    }
    return this.enqueue(cmd);
  }

  setSticks(s: Sticks): void {
    this.rcLoop.setSticks(s);
  }

  async close(): Promise<void> {
    if (this.closed) return;
    this.closed = true;
    this.epoch++;
    this.deferredLand?.resolve({ ok: false, reason: "cancelled" });
    this.deferredLand = null;
    this.landSentAt = null;
    this.stopKeepalive();
    this.rcLoop.stop();
    this.linkMonitor.stop();
    this.queue.dispose();
    this.unsubState();
    try {
      await this.transport.close();
    } finally {
      this.setBase("idle");
    }
  }

  /** sdk, takingoff, flying, landing: where control and read commands are allowed. */
  private videoPhase(): boolean {
    return this.base === "sdk" || this.base === "takingoff" || this.base === "flying" || this.base === "landing";
  }

  private invalidPhase(): CommandResult {
    return invalid(`invalid phase: ${this.base}`);
  }

  private height(): number {
    const h = this.lastState?.h;
    return typeof h === "number" ? h : Number.NaN;
  }

  private enqueue(cmd: TelloCommand): Promise<CommandResult> {
    this.lastEnqueueAt = Date.now();
    return this.queue.enqueue(cmd);
  }

  private startKeepalive(): void {
    if (this.keepaliveTimer !== undefined) return;
    this.keepaliveTimer = setInterval(() => {
      if (this.queue.inFlight !== null || this.queue.waiting > 0) return;
      if (Date.now() - this.lastEnqueueAt < this.keepaliveMs) return;
      void this.enqueue(read("battery?"));
    }, this.keepaliveMs);
  }

  private stopKeepalive(): void {
    if (this.keepaliveTimer !== undefined) {
      clearInterval(this.keepaliveTimer);
      this.keepaliveTimer = undefined;
    }
  }

  private setBase(p: Phase): void {
    this.base = p;
    this.recompute();
  }

  private recompute(): void {
    const lost = this.linkMonitor.status === "lost" && this.base !== "idle" && this.base !== "connecting";
    const next: Phase = lost ? "lost" : this.base;
    if (next === this.shown) return;
    this.shown = next;
    this.emit("phase", next);
  }

  private emit<K extends keyof SessionEvents>(event: K, value: SessionEvents[K]): void {
    const set = this.listeners[event] as Set<(v: SessionEvents[K]) => void>;
    for (const cb of [...set]) {
      try {
        cb(value);
      } catch {
        // one throwing subscriber must not block the others or the caller
      }
    }
  }
}
