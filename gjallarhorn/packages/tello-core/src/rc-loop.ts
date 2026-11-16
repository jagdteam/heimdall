import { encodeCommand, rc } from "./commands";
import { TELLO_DEFAULTS } from "./defaults";
import type { UdpTransport } from "./transport";

/** Stick positions, each -100..100. */
export interface Sticks {
  lr: number;
  fb: number;
  ud: number;
  yaw: number;
}

export interface RcLoopOptions {
  port?: number;
  intervalMs?: number;
  staleInputMs?: number;
}

/** Sends the rc stick command on a fixed interval. Sends neutral when input is missing, stale or the link is lost. */
export class RcLoop {
  private readonly port: number;
  private readonly intervalMs: number;
  private readonly staleInputMs: number;
  private sticks: Sticks | null = null;
  private lastInputAt = 0;
  private linkLost = false;
  private held = false;
  private timer: ReturnType<typeof setInterval> | undefined;
  private errors = 0;

  /** Use the given port and timings, or the defaults from TELLO_DEFAULTS. */
  constructor(
    private readonly transport: UdpTransport,
    opts: RcLoopOptions = {},
  ) {
    this.port = opts.port ?? TELLO_DEFAULTS.commandPort;
    this.intervalMs = opts.intervalMs ?? TELLO_DEFAULTS.rcIntervalMs;
    this.staleInputMs = opts.staleInputMs ?? TELLO_DEFAULTS.rcStaleInputMs;
  }

  /** Store the latest sticks and note when they arrived (older than staleInputMs counts as no input). */
  setSticks(s: Sticks): void {
    this.sticks = { lr: s.lr, fb: s.fb, ud: s.ud, yaw: s.yaw };
    this.lastInputAt = Date.now();
  }

  /** Tell the loop whether the link is lost; while lost it sends neutral. */
  setLinkLost(lost: boolean): void {
    this.linkLost = lost;
  }

  /** While held, every tick sends neutral regardless of the sticks. */
  hold(on: boolean): void {
    this.held = on;
  }

  /** Idempotent. Sends one tick immediately, then one every intervalMs. */
  start(): void {
    if (this.timer !== undefined) return;
    this.timer = setInterval(() => this.tick(), this.intervalMs);
    this.tick();
  }

  /** Idempotent. Clears hold and forgets the sticks. If it was running, sends one neutral rc. */
  stop(): void {
    this.held = false;
    this.sticks = null;
    if (this.timer === undefined) return;
    clearInterval(this.timer);
    this.timer = undefined;
    this.sendNeutral();
  }

  /** True while the loop's timer is set and rc packets are being sent. */
  get running(): boolean {
    return this.timer !== undefined;
  }

  /** How many rc sends have failed since the loop was made. */
  get sendErrors(): number {
    return this.errors;
  }

  /** One rc frame: neutral when held, link lost, no sticks or input too old; otherwise the stored sticks. */
  private tick(): void {
    const s = this.sticks;
    if (!s || this.held || this.linkLost || Date.now() - this.lastInputAt > this.staleInputMs) {
      this.sendNeutral();
      return;
    }
    this.sendRc(rc(s.lr, s.fb, s.ud, s.yaw));
  }

  /** Send a neutral rc frame (all zeros). */
  private sendNeutral(): void {
    this.sendRc(rc(0, 0, 0, 0));
  }

  /** Send an rc frame; a failed send is only counted, because rc has no reply and is sent again soon. */
  private sendRc(cmd: ReturnType<typeof rc>): void {
    this.transport.send(this.port, encodeCommand(cmd)).then(
      () => undefined,
      () => {
        this.errors++;
      },
    );
  }
}
