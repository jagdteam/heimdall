import { TELLO_DEFAULTS } from "./defaults";

export type LinkStatus = "ok" | "degraded" | "lost";

export interface LinkMonitorOptions {
  degradedMs?: number;
  lostMs?: number;
  checkIntervalMs?: number;
}

/** Watches link health from the arrival times of state packets. */
export class LinkMonitor {
  private readonly degradedMs: number;
  private readonly lostMs: number;
  private readonly checkIntervalMs: number;
  private current: LinkStatus = "lost";
  private lastHeartbeat: number | null = null;
  private timer: ReturnType<typeof setInterval> | null = null;
  private readonly listeners = new Set<(s: LinkStatus) => void>();

  /** Use the given thresholds, or the defaults from TELLO_DEFAULTS (check interval 100 ms). */
  constructor(opts: LinkMonitorOptions = {}) {
    this.degradedMs = opts.degradedMs ?? TELLO_DEFAULTS.linkDegradedMs;
    this.lostMs = opts.lostMs ?? TELLO_DEFAULTS.linkLostMs;
    this.checkIntervalMs = opts.checkIntervalMs ?? 100;
  }

  /** Starts the check interval. Status stays "lost" until the first heartbeat. */
  start(): void {
    if (this.timer !== null) return;
    this.timer = setInterval(() => this.check(), this.checkIntervalMs);
  }

  /** Call once per state packet. Status becomes "ok" immediately. */
  heartbeat(): void {
    this.lastHeartbeat = Date.now();
    this.set("ok");
  }

  /** The link status right now: ok, degraded or lost. */
  get status(): LinkStatus {
    return this.current;
  }

  /** Subscribe to status changes; returns the function that unsubscribes. */
  onChange(cb: (s: LinkStatus) => void): () => void {
    this.listeners.add(cb);
    return () => {
      this.listeners.delete(cb);
    };
  }

  /** Stop the check interval. */
  stop(): void {
    if (this.timer !== null) {
      clearInterval(this.timer);
      this.timer = null;
    }
  }

  /** Set the status from how old the last heartbeat is: lost, degraded or ok. Does nothing before the first heartbeat. */
  private check(): void {
    if (this.lastHeartbeat === null) return;
    const age = Date.now() - this.lastHeartbeat;
    if (age >= this.lostMs) this.set("lost");
    else if (age >= this.degradedMs) this.set("degraded");
    else this.set("ok");
  }

  /** Change the status and tell every listener, but only when it really changed. */
  private set(s: LinkStatus): void {
    if (s === this.current) return;
    this.current = s;
    for (const cb of [...this.listeners]) cb(s);
  }
}
