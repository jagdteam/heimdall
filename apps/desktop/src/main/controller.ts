import {
  TelloSession,
  type CommandResult,
  type LinkStatus,
  type Phase,
  type SessionOptions,
  type TelloState,
  type UdpTransport,
} from "@gjallarhorn/tello-core";

export interface Snapshot {
  phase: Phase;
  basePhase: Phase;
  link: LinkStatus;
  battery: number | null;
  heightCm: number | null;
  /** Newest first, max 5 lines. */
  log: string[];
  droneIp: string;
}

export interface ControllerOptions {
  droneIp: string;
  createTransport: () => Promise<UdpTransport>;
  session?: SessionOptions;
}

const MAX_LOG = 5;

/** Owns one TelloSession for the desktop UI and turns its events into snapshots. */
export class FlightController {
  private session: TelloSession | undefined;
  private connecting: Promise<CommandResult> | undefined;
  private log: string[] = [];
  private latest: TelloState | null = null;
  private unsubs: Array<() => void> = [];
  private closed = false;

  constructor(
    private readonly opts: ControllerOptions,
    private readonly onSnapshot: (s: Snapshot) => void,
  ) {}

  snapshot(): Snapshot {
    const s = this.session;
    return {
      phase: s?.phase ?? "idle",
      basePhase: s?.basePhase ?? "idle",
      link: s?.link ?? "lost",
      battery: this.latest?.bat ?? null,
      heightCm: this.latest?.h ?? null,
      log: [...this.log],
      droneIp: this.opts.droneIp,
    };
  }

  connect(): Promise<CommandResult> {
    if (this.connecting) return this.connecting;
    const p = this.doConnect().finally(() => {
      this.connecting = undefined;
    });
    this.connecting = p;
    return p;
  }

  takeoff(): Promise<CommandResult> {
    return this.act("takeoff", (s) => s.takeoff());
  }

  land(): Promise<CommandResult> {
    return this.act("land", (s) => s.land());
  }

  emergency(): Promise<CommandResult> {
    return this.act("emergency", (s) => s.emergency());
  }

  async close(): Promise<void> {
    if (this.closed) return;
    this.closed = true;
    for (const u of this.unsubs) u();
    this.unsubs = [];
    await this.session?.close();
  }

  private async doConnect(): Promise<CommandResult> {
    if (!this.session) {
      let transport: UdpTransport;
      try {
        transport = await this.opts.createTransport();
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        this.addLog(`Connection failed: ${message}`);
        return { ok: false, reason: "send-failed", reply: message };
      }
      const session = new TelloSession(transport, this.opts.session);
      this.session = session;
      this.unsubs.push(
        session.on("phase", () => this.emit()),
        session.on("link", () => this.emit()),
        session.on("state", (st) => {
          this.latest = st;
          this.emit();
        }),
      );
    }
    const session = this.session;
    return this.act("command", () => session.connect());
  }

  private async act(text: string, run: (s: TelloSession) => Promise<CommandResult>): Promise<CommandResult> {
    const s = this.session;
    if (!s) return { ok: false, reason: "error", reply: "not connected" };
    this.addLog(`Sent: ${text}`);
    const r = await run(s);
    this.addLog(`Drone: ${r.reply ?? (r.ok ? "ok" : r.reason)}`);
    return r;
  }

  private addLog(line: string): void {
    this.log = [line, ...this.log].slice(0, MAX_LOG);
    this.emit();
  }

  private emit(): void {
    if (this.closed) return;
    this.onSnapshot(this.snapshot());
  }
}
