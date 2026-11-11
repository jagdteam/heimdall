import {
  TELLO_DEFAULTS,
  TelloSession,
  type CommandResult,
  type LinkStatus,
  type Phase,
  type SessionOptions,
  type TelloCommand,
  type TelloState,
  type UdpTransport,
  decodeReply,
  parseState,
} from "@gjallarhorn/tello-core";
import type { WifiStatus } from "./wifi-types";
import { isUiAction, isUiSource, resetBlock, type Recorder } from "./flight-types";
import { wrapTransport } from "./recording-transport";

export type DroneMode = "pretend" | "real";

export interface DroneEndpoint {
  mode: DroneMode;
  droneIp: string;
  commandPort: number;
  /** Our own command socket port; 0 = any free port. */
  localCommandPort: number;
  statePort: number;
}

export interface LogEntry {
  /** HH:MM:SS, local time. */
  time: string;
  text: string;
}

export interface Snapshot {
  phase: Phase;
  basePhase: Phase;
  link: LinkStatus;
  battery: number | null;
  heightCm: number | null;
  /** Newest first, max 8 lines. */
  log: LogEntry[];
  droneIp: string;
  mode: DroneMode;
  wifi: WifiStatus;
  hint: string | null;
  /** True while the link is lost: battery and height are the last values we saw. */
  stale: boolean;
  /** True when the real drone endpoint is not the standard Tello IP. */
  nonStandardIp: boolean;
  /** Loud, persistent failure message for land or emergency; null when clear. */
  alert: string | null;
  /** Path of the newest flight log file (kept after the session ends); null before the first session. */
  logPath: string | null;
  /** The newest action still waiting for the drone's answer; null when none. sinceMs is Date.now() at enqueue. */
  pending: { command: string; sinceMs: number } | null;
  /** True while a land is deferred until the takeoff finishes. */
  landPending: boolean;
  /** Epoch ms when the current land was sent; null when no land is waiting for a reply. The renderer times the wait itself. */
  landSentAtMs: number | null;
  /** Bumped whenever the sticks must be re-armed (the renderer resets its arming on every change). */
  stickArmEpoch: number;
  /** Sticky: the drone may be off the ground (flying phases or h > 0). Cleared by a fresh h == 0 or an acknowledged land/emergency. Survives Reset. */
  mayBeAirborne: boolean;
  /** True after the motors stopped in flight (crash or emergency) until the next takeoff or ground confirmation: the pilot may confirm the ground even with the link up. */
  motorsDown: boolean;
}

export interface ControllerOptions {
  endpoints: Record<DroneMode, DroneEndpoint>;
  initialMode: DroneMode;
  createTransport: (t: DroneEndpoint) => Promise<UdpTransport>;
  /** Ports come from the endpoint. */
  session?: Omit<SessionOptions, "commandPort" | "statePort">;
  /** How long to wait for the first status message after connecting. Default 3000. */
  noStateHintMs?: number;
  /** Flight recorder; one file per connect-to-disconnect session. */
  recorder?: Recorder;
  /** Written into each session line. Default "dev". */
  appVersion?: string;
  /** Called with the log path after a session's recorder has stopped. */
  onSessionEnd?: (logPath: string) => void;
  /** A takeoff running longer than this shows a hint. Default 8000. */
  takeoffLongHintMs?: number;
}

export type ActionResult = { ok: true } | { ok: false; message: string };

export type ProbeResult =
  | { ok: true; results: Array<{ command: string; reply: string }> }
  | { ok: false; message: string };

/** A control command for the probe; built here so tello-core stays unchanged. */
function probeCommand(text: string): TelloCommand {
  return { text, kind: "control", priority: 0, timeoutMs: TELLO_DEFAULTS.commandTimeoutMs, expectsReply: true };
}

const MAX_LOG = 8;
const LOST_LINK_WAIT_MS = 5000;
const GROUND_SAMPLES = 3;
const ERROR_EVENT_GAP_MS = 1000;
const RESET_BUSY = "Reset in progress";
const LAND_FIRST = "Land first: the drone may still be in the air";
const STANDARD_IP = "192.168.10.1";
const LAND_WAIT_MS = 25_000;
const NO_STATE_HINT_REAL =
  "Connected, but no status messages from the drone. Check Windows Firewall allows Gjallarhorn on Public networks.";
const NO_STATE_HINT_PRETEND = "Connected, but the pretend drone sends no status. Is fake-tello on the right ports?";
const TIMEOUT_HINT =
  "No answer from the drone. Check: laptop on the TELLO Wi-Fi? Windows Firewall allowing Gjallarhorn on Public networks?";

const LAND_WHILE_TAKEOFF_HINT =
  "Land requested: the drone will land as soon as its takeoff finishes. Hold Emergency to stop the motors now.";
/** Reply the session gives an emergency or land that the drone never answered but whose motors were seen to stop. */
const CONFIRMED_BY_STATE = "confirmed by state";
const TAKEOFF_LONG_HINT = "Takeoff is taking longer than usual. Hold Emergency if the drone is in trouble.";
/** Refusals that never reached the drone and say nothing about the landing itself. */
const QUIET_LAND_REFUSALS = new Set(["land retry not yet allowed", "invalid phase: landing", "no land in flight"]);
const NO_REPLY_HINT =
  "The drone is sending status but not answering commands. Turn the drone off and on, rejoin its Wi-Fi, then Connect.";

const COMMAND_NAMES: Record<string, string> = {
  command: "Connect",
  takeoff: "Take off",
  land: "Land",
  emergency: "Emergency stop",
};

/** The session's view of the kept transport: everything passes through, close() does nothing. */
function keepOpen(t: UdpTransport): UdpTransport {
  return {
    send: (port, data) => t.send(port, data),
    onMessage: (port, handler) => t.onMessage(port, handler),
    close: async () => {},
  };
}

function clock(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

/** Owns one TelloSession for the desktop UI and turns its events into snapshots. */
export class FlightController {
  private session: TelloSession | undefined;
  /** The one real (recording-wrapped) transport; outlives sessions so Reset keeps the bound command port. */
  private transport: UdpTransport | undefined;
  private mayBeAirborne = false;
  private motorsDown = false;
  /** Consecutive fresh state packets with h == 0 seen outside the flying phases. */
  private zeroStates = 0;
  private lastErrorEventAt = 0;
  private resetting: Promise<ActionResult> | undefined;
  private connecting: Promise<CommandResult> | undefined;
  private log: LogEntry[] = [];
  private mode: DroneMode;
  private wifi: WifiStatus = { supported: false, connected: false, ssid: null, onTello: false, signalPct: null };
  private hint: string | null = null;
  /** Set by transport errors; kept apart so a successful command does not wipe it. */
  private netHint: string | null = null;
  private alert: string | null = null;
  private stateTimer: ReturnType<typeof setTimeout> | undefined;
  private closing: Promise<void> | undefined;
  private latest: TelloState | null = null;
  private unsubs: Array<() => void> = [];
  private closed = false;
  private recording = false;
  private lastHint: string | null = null;
  private lastAlert: string | null = null;
  /** Actions waiting for the drone, oldest first. */
  private pending: Array<{ command: string; sinceMs: number }> = [];
  /** Identifies the running hop test while its takeoff is pending; null otherwise. */
  private hopToken: object | null = null;
  /** Date.now() when the session entered takingoff; null otherwise. */
  private takeoffSince: number | null = null;

  constructor(
    private readonly opts: ControllerOptions,
    private readonly onSnapshot: (s: Snapshot) => void,
  ) {
    this.mode = opts.initialMode;
  }

  snapshot(): Snapshot {
    const s = this.session;
    const link = s?.link ?? "lost";
    return {
      phase: s?.phase ?? "idle",
      basePhase: s?.basePhase ?? "idle",
      link,
      battery: this.latest?.bat ?? null,
      heightCm: this.latest?.h ?? null,
      log: [...this.log],
      droneIp: this.opts.endpoints[this.mode].droneIp,
      mode: this.mode,
      wifi: { ...this.wifi },
      hint: this.netHint ?? this.hint ?? this.takeoffHint(),
      stale: this.latest !== null && link === "lost",
      nonStandardIp: this.opts.endpoints.real.droneIp !== STANDARD_IP,
      alert: this.alert,
      logPath: this.opts.recorder?.path ?? null,
      pending: this.pending.length > 0 ? { ...this.pending[this.pending.length - 1]! } : null,
      landPending: s?.landPending ?? false,
      landSentAtMs: s?.landSentAtMs ?? null,
      stickArmEpoch: s?.stickArmEpoch ?? 0,
      mayBeAirborne: this.mayBeAirborne,
      motorsDown: this.motorsDown,
    };
  }

  private takeoffHint(): string | null {
    this.noteTakeoff();
    const since = this.takeoffSince;
    if (since === null) return null;
    return Date.now() - since > (this.opts.takeoffLongHintMs ?? 8000) ? TAKEOFF_LONG_HINT : null;
  }

  private noteTakeoff(): void {
    if (this.session?.basePhase === "takingoff") this.takeoffSince ??= Date.now();
    else this.takeoffSince = null;
  }

  /** Stick input from the pilot. Four finite numbers, rounded and clamped to -100..100; anything else, or no session, is ignored. */
  setSticks(s: unknown): void {
    if (!this.session || typeof s !== "object" || s === null) return;
    const o = s as Record<string, unknown>;
    const v = [o.lr, o.fb, o.ud, o.yaw];
    if (!v.every((x) => typeof x === "number" && Number.isFinite(x))) return;
    const c = (x: unknown) => Math.max(-100, Math.min(100, Math.round(x as number))) + 0;
    this.session.setSticks({ lr: c(o.lr), fb: c(o.fb), ud: c(o.ud), yaw: c(o.yaw) });
  }

  /** True while a session (and so a flight log) is open. */
  hasSession(): boolean {
    return this.session !== undefined;
  }

  /** Records a UI action in the flight log. Unknown actions or sources are ignored. */
  uiEvent(action: unknown, source: unknown): void {
    if (!isUiAction(action) || !isUiSource(source)) return;
    this.opts.recorder?.record({ type: "ui", action, source });
  }

  connect(): Promise<CommandResult> {
    if (this.connecting) return this.connecting;
    const p = this.doConnect().finally(() => {
      this.connecting = undefined;
    });
    this.connecting = p;
    return p;
  }

  dismissAlert(): void {
    if (this.alert === null) return;
    this.alert = null;
    this.emit();
  }

  setWifi(status: WifiStatus): void {
    if (JSON.stringify(status) === JSON.stringify(this.wifi)) return;
    this.wifi = { ...status };
    this.recordWifi();
    this.emit();
  }

  async setMode(mode: DroneMode): Promise<ActionResult> {
    if (this.resetting) return { ok: false, message: RESET_BUSY };
    if (this.mayBeAirborne) return { ok: false, message: LAND_FIRST };
    if (this.session && this.session.basePhase !== "idle") {
      return { ok: false, message: "Land and disconnect first" };
    }
    await this.discardSession(true);
    this.mode = mode;
    this.hint = null;
    this.netHint = null;
    this.addLog(mode === "pretend" ? "Switched to pretend drone" : "Switched to real drone");
    return { ok: true };
  }

  async disconnect(): Promise<ActionResult> {
    if (this.resetting) return { ok: false, message: RESET_BUSY };
    if (!this.session || this.session.basePhase !== "sdk") {
      return { ok: false, message: "Only on the ground" };
    }
    if (this.mayBeAirborne) return { ok: false, message: LAND_FIRST };
    await this.discardSession(true);
    this.netHint = null;
    this.addLog("Disconnected");
    return { ok: true };
  }

  /**
   * Tear down a stuck connection and connect again in the same mode. Refused while the link is OK and the
   * drone is taking off, flying or landing: the pilot must use Land or Emergency then.
   */
  reset(): Promise<ActionResult> {
    if (this.resetting) return this.resetting;
    const block = resetBlock(this.session?.phase ?? "idle", this.session?.basePhase ?? "idle", this.mayBeAirborne);
    if (block !== null) return Promise.resolve({ ok: false, message: block });
    const p = this.doReset().finally(() => {
      if (this.resetting === p) this.resetting = undefined;
    });
    this.resetting = p;
    return p;
  }

  private async doReset(): Promise<ActionResult> {
    // Only the session is replaced; the transport (and its bound command port) stays.
    await this.discardSession();
    await this.connecting?.catch(() => {});
    await this.discardSession(); // a connect that was still creating its session
    if (!this.mayBeAirborne) this.alert = null;
    this.hint = null;
    this.netHint = null;
    this.addLog("Reset");
    const r = await this.connect();
    return r.ok ? { ok: true } : { ok: false, message: r.reply ?? r.reason };
  }

  /**
   * Pilot override for a drone that cannot report: only while mayBeAirborne is set and the link is lost, or the motors stopped in flight.
   * The renderer records the "confirm-ground" ui action.
   */
  async confirmOnGround(): Promise<ActionResult> {
    if (!this.mayBeAirborne) return { ok: false, message: "Nothing to confirm" };
    if ((this.session?.link ?? "lost") !== "lost" && !this.motorsDown) {
      return { ok: false, message: "The drone is reporting; wait for its height" };
    }
    this.mayBeAirborne = false;
    this.motorsDown = false;
    this.zeroStates = 0;
    this.addLog("Pilot confirmed the drone is on the ground");
    return { ok: true };
  }

  takeoff(): Promise<CommandResult> {
    return this.act("takeoff", (s) => s.takeoff());
  }

  /** Take off, then land as soon as the takeoff is acknowledged. A manual land or emergency cancels the landing step. */
  async hop(): Promise<CommandResult> {
    const s = this.session;
    if (!s || s.basePhase !== "sdk" || s.link === "lost" || (this.latest?.h ?? 0) > 0) {
      return { ok: false, reason: "error", reply: "takeoff not allowed now" };
    }
    this.addLog("Hop test: take off, then land as soon as the drone is ready");
    const token = {};
    this.hopToken = token;
    const r = await this.takeoff();
    if (this.hopToken !== token) return r;
    this.hopToken = null;
    if (!r.ok) return r;
    return this.land();
  }

  /** True when no session can send commands (none, idle or connecting). */
  private noSendingSession(): boolean {
    const b = this.session?.basePhase;
    return b === undefined || b === "idle" || b === "connecting";
  }

  /** Writes land or emergency straight to the kept transport. Sent, not acknowledged. */
  private async rawSend(text: "land" | "emergency"): Promise<CommandResult> {
    const t = this.transport;
    if (!t) return { ok: false, reason: "send-failed", reply: "not connected" };
    this.addLog(`${COMMAND_NAMES[text]} (sent directly, no session)`);
    try {
      await t.send(this.opts.endpoints[this.mode].commandPort, new TextEncoder().encode(text));
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      this.alert =
        text === "emergency"
          ? `EMERGENCY NOT SENT: ${message}. Press Emergency again.`
          : `LAND NOT SENT: ${message}. Press Land again.`;
      this.addLog(`Could not send: ${message}`, "error");
      return { ok: false, reason: "send-failed", reply: message };
    }
    return { ok: true, reply: "sent, not acknowledged" };
  }

  private noteAirborne(): void {
    const b = this.session?.basePhase;
    if (b === "takingoff" || b === "flying" || b === "landing" || (this.latest?.h ?? 0) > 0) this.mayBeAirborne = true;
  }

  land(): Promise<CommandResult> {
    this.hopToken = null;
    if (this.mayBeAirborne && this.noSendingSession()) return this.rawSend("land");
    if (this.session?.basePhase === "takingoff") {
      this.hint = LAND_WHILE_TAKEOFF_HINT;
      this.emit();
    }
    return this.act("land", (s) => s.land());
  }

  /** Pilot-initiated retry of a land that got no answer. The session refuses it before its wait is over. */
  retryLand(): Promise<CommandResult> {
    this.hopToken = null;
    const sentAt = this.session?.landSentAtMs ?? null;
    const waited = sentAt === null ? 0 : Math.round((Date.now() - sentAt) / 1000);
    return this.act("land", (s) => s.retryLand(), `Land again (no answer for ${waited} s)`);
  }

  emergency(): Promise<CommandResult> {
    this.hopToken = null;
    if (this.mayBeAirborne && this.noSendingSession()) return this.rawSend("emergency");
    return this.act("emergency", (s) => s.emergency());
  }

  /**
   * Ground-only questions to the drone: sdk?, wifi?, downvision 1 (then downvision 0 if it said ok,
   * to put the front camera back). Refused unless on the ground.
   */
  async probe(): Promise<ProbeResult> {
    const s = this.session;
    if (!s || s.basePhase !== "sdk" || this.latest?.h !== 0) return { ok: false, message: "Only on the ground" };
    const results: Array<{ command: string; reply: string }> = [];
    const ask = async (text: string): Promise<CommandResult> => {
      const startedAt = Date.now();
      const r = await s.run(probeCommand(text));
      const reply = r.ok ? r.reply : (r.reply ?? r.reason);
      results.push({ command: text, reply });
      const rec: { type: "result"; command: string; ok: boolean; reason?: string; reply?: string; latencyMs: number } = {
        type: "result",
        command: text,
        ok: r.ok,
        latencyMs: Date.now() - startedAt,
      };
      if (!r.ok) rec.reason = r.reason;
      if (r.reply !== undefined) rec.reply = r.reply;
      this.opts.recorder?.record(rec);
      this.addLog(`Probe ${text}: ${reply}`);
      return r;
    };
    await ask("sdk?");
    await ask("wifi?");
    const dv = await ask("downvision 1");
    if (dv.ok && dv.reply === "ok") await ask("downvision 0");
    return { ok: true, results };
  }

  /** True when the drone may be off the ground: the sticky mayBeAirborne flag, flying phases, or last height above 0. */
  isAirborne(): boolean {
    if (this.mayBeAirborne) return true;
    const b = this.session?.basePhase;
    if (b === "takingoff" || b === "flying" || b === "landing") return true;
    return b === "sdk" && (this.latest?.h ?? 0) > 0;
  }

  /**
   * Land first if the drone may be airborne, wait until it reports the ground (or maxWaitMs),
   * then close. On the ground it just closes.
   */
  closeSafely(maxWaitMs: number = LAND_WAIT_MS): Promise<void> {
    if (this.closing) return this.closing;
    this.closing = this.doCloseSafely(maxWaitMs);
    return this.closing;
  }

  private async doCloseSafely(maxWaitMs: number): Promise<void> {
    if (this.isAirborne()) {
      this.addLog("Landing before closing");
      void this.land();
      // a lost link means no state will tell us the height: do not wait the full time
      const linkLost = (this.session?.link ?? "lost") === "lost";
      const deadline = Date.now() + (linkLost ? Math.min(maxWaitMs, LOST_LINK_WAIT_MS) : maxWaitMs);
      while (Date.now() < deadline && !this.onTheGround()) {
        await new Promise((r) => setTimeout(r, 50));
      }
    }
    await this.close();
  }

  private onTheGround(): boolean {
    return !this.mayBeAirborne && (this.latest?.h ?? 0) === 0;
  }

  async close(): Promise<void> {
    if (this.closed) return;
    this.closed = true;
    this.clearStateTimer();
    for (const u of this.unsubs) u();
    this.unsubs = [];
    await this.session?.close();
    await this.closeTransport();
    this.stopRecording();
  }

  private async closeTransport(): Promise<void> {
    const t = this.transport;
    this.transport = undefined;
    await t?.close().catch(() => {});
  }

  private recordWifi(): void {
    const w = this.wifi;
    this.opts.recorder?.record({ type: "wifi", connected: w.connected, ssid: w.ssid, signalPct: w.signalPct });
  }

  private stopRecording(): void {
    const rec = this.opts.recorder;
    if (!rec || !this.recording) return;
    this.recording = false;
    rec.stop();
    const path = rec.path;
    if (path) {
      try {
        this.opts.onSessionEnd?.(path);
      } catch (err) {
        console.error("onSessionEnd failed", err);
      }
    }
  }

  private clearStateTimer(): void {
    if (this.stateTimer !== undefined) clearTimeout(this.stateTimer);
    this.stateTimer = undefined;
  }

  /** Closes the session and its flight log. The transport stays open unless closeTransport is true. */
  private async discardSession(closeTransport = false): Promise<void> {
    this.clearStateTimer();
    const session = this.session;
    for (const u of this.unsubs) u();
    this.unsubs = [];
    this.session = undefined;
    this.latest = null;
    await session?.close();
    this.stopRecording();
    if (closeTransport) await this.closeTransport();
  }

  private async doConnect(): Promise<CommandResult> {
    if (!this.session) {
      const endpoint = this.opts.endpoints[this.mode];
      if (!this.transport) {
        let created: UdpTransport;
        try {
          created = await this.opts.createTransport(endpoint);
        } catch (err) {
          const message = err instanceof Error ? err.message : String(err);
          if ((err as { code?: string } | null)?.code === "EADDRINUSE") {
            this.hint = `Local port ${endpoint.localCommandPort} is busy (another Gjallarhorn, fake-tello or Tello app?). Close it and try again.`;
          }
          this.addLog(`Connection failed: ${message}`, "error");
          return { ok: false, reason: "send-failed", reply: message };
        }
        if (this.closed) {
          await created.close().catch(() => {});
          return { ok: false, reason: "cancelled" };
        }
        this.transport = this.opts.recorder ? wrapTransport(created, this.opts.recorder, endpoint.commandPort) : created;
      }
      const transport = this.transport;
      const rec = this.opts.recorder;
      if (rec) {
        rec.start({
          mode: this.mode,
          droneIp: endpoint.droneIp,
          commandPort: endpoint.commandPort,
          statePort: endpoint.statePort,
          appVersion: this.opts.appVersion ?? "dev",
        });
        this.recording = true;
        this.lastHint = this.netHint ?? this.hint;
        this.lastAlert = this.alert;
        if (this.wifi.supported) this.recordWifi();
        this.unsubs.push(
          transport.onMessage(endpoint.statePort, (data) => {
            const { extra: _extra, ...fields } = parseState(data);
            rec.record({ type: "state", raw: decodeReply(data), ...fields });
          }),
        );
      }
      if ("onError" in transport && typeof transport.onError === "function") {
        const onError = transport.onError as (h: (e: Error) => void) => () => void;
        this.unsubs.push(onError.call(transport, (err) => this.transportError(err)));
      }
      this.zeroStates = 0;
      const session = new TelloSession(keepOpen(transport), {
        ...this.opts.session,
        commandPort: endpoint.commandPort,
        statePort: endpoint.statePort,
      });
      this.session = session;
      this.unsubs.push(
        session.on("phase", () => {
          if (session.basePhase === "takingoff") this.motorsDown = false;
          this.noteTakeoff();
          this.noteAirborne();
          if (this.mayBeAirborne) this.zeroStates = 0;
          this.opts.recorder?.record({ type: "phase", phase: session.phase, basePhase: session.basePhase });
          this.emit();
        }),
        session.on("motorsStopped", ({ reason }) => {
          this.opts.recorder?.record({ type: "motors-stopped", reason });
          this.motorsDown = reason === "crash" || reason === "emergency";
          if (reason === "landed") {
            this.addLog("Landed: motors stopped");
          } else if (reason === "crash") {
            this.addLog("Drone is down: motors stopped during flight", "error");
            this.alert = "DRONE DOWN: motors stopped. Check the drone.";
          }
          // mayBeAirborne is left alone: h can be nonsense after a crash. It clears through the
          // normal fresh h == 0 rule or the pilot's ground confirmation.
          this.emit();
        }),
        session.on("link", (status) => {
          this.opts.recorder?.record({ type: "link", status });
          this.emit();
        }),
        session.on("state", (st) => {
          this.latest = st;
          const b = session.basePhase;
          if (b === "takingoff" || b === "flying" || b === "landing" || (st.h ?? 0) > 0) {
            this.mayBeAirborne = true;
            this.zeroStates = 0;
          } else if (st.h === 0 && ++this.zeroStates >= GROUND_SAMPLES) {
            this.mayBeAirborne = false;
          }
          if (this.hint === NO_STATE_HINT_REAL || this.hint === NO_STATE_HINT_PRETEND) this.hint = null;
          this.emit();
        }),
      );
    }
    const session = this.session;
    const r = await this.act("command", () => session.connect());
    if (r.ok) this.watchForState(session);
    return r;
  }

  private watchForState(session: TelloSession): void {
    this.clearStateTimer();
    this.stateTimer = setTimeout(() => {
      this.stateTimer = undefined;
      if (this.session !== session || this.latest !== null || this.netHint !== null) return;
      this.hint = this.mode === "real" ? NO_STATE_HINT_REAL : NO_STATE_HINT_PRETEND;
      this.emit();
    }, this.opts.noStateHintMs ?? 3000);
  }

  private transportError(err: Error): void {
    const code = (err as { code?: string }).code;
    const now = Date.now();
    const quiet = now - this.lastErrorEventAt < ERROR_EVENT_GAP_MS;
    if (!quiet) {
      this.lastErrorEventAt = now;
      this.opts.recorder?.record({ type: "error", message: err.message });
    }
    this.netHint =
      code === "EADDRINUSE"
        ? `Could not open the drone status port (${err.message}). Is another Gjallarhorn or fake-tello running?`
        : `Network error: ${err.message}`;
    if (!quiet) this.addLog(`Network error: ${err.message}`, "error");
  }

  private async act(
    text: string,
    run: (s: TelloSession) => Promise<CommandResult>,
    label?: string,
  ): Promise<CommandResult> {
    const s = this.session;
    if (!s) return { ok: false, reason: "error", reply: "not connected" };
    const startedAt = Date.now();
    const entry = { command: text, sinceMs: startedAt };
    this.pending.push(entry);
    this.addLog(label ?? COMMAND_NAMES[text] ?? text);
    let r: CommandResult;
    try {
      r = await run(s);
    } finally {
      this.pending = this.pending.filter((p) => p !== entry);
    }
    const result: { type: "result"; command: string; ok: boolean; reason?: string; reply?: string; latencyMs: number } = {
      type: "result",
      command: text,
      ok: r.ok,
      latencyMs: Date.now() - startedAt,
    };
    if (!r.ok) result.reason = r.reason;
    if (r.reply !== undefined) result.reply = r.reply;
    this.opts.recorder?.record(result);
    if (text === "land" || text === "emergency") {
      if (r.ok) this.alert = null;
      else if (r.reason !== "cancelled" && !(r.reason === "error" && QUIET_LAND_REFUSALS.has(r.reply ?? ""))) {
        const why = r.reply ?? r.reason;
        this.alert =
          text === "emergency"
            ? `EMERGENCY STOP FAILED: ${why}. Use Land, or wait for auto-land.`
            : `LAND FAILED: ${why}. Press Land again.`;
      }
    }
    if (text === "land" && this.hint === LAND_WHILE_TAKEOFF_HINT) this.hint = null;
    if (r.ok) {
      // The takeoff's own ok must not wipe the "landing after takeoff" warning; the land result does.
      if (this.hint !== LAND_WHILE_TAKEOFF_HINT) this.hint = null;
      if (r.reply !== CONFIRMED_BY_STATE) this.addLog("Drone said ok");
      else if (text === "emergency") this.addLog("Emergency confirmed: motors stopped");
      // a land confirmed by state is logged once, as "Landed: motors stopped", by the motorsStopped handler
    } else if (r.reason === "timeout") {
      if (text === "command" && this.mode === "real") {
        this.hint = s.link !== "lost" ? NO_REPLY_HINT : TIMEOUT_HINT;
      }
      this.addLog("No answer from the drone", "error");
    } else if (r.reason === "error") {
      this.addLog(`Drone said: ${r.reply ?? "error"}`, "error");
    } else if (r.reason === "send-failed") {
      this.addLog(`Could not send: ${r.reply ?? "unknown error"}`, "error");
    } else {
      this.addLog("Cancelled");
    }
    return r;
  }

  private addLog(line: string, level: "info" | "error" = "info"): void {
    if (this.recording) this.opts.recorder?.record({ type: "log", text: line, level });
    this.log = [{ time: clock(), text: line }, ...this.log].slice(0, MAX_LOG);
    this.emit();
  }

  private emit(): void {
    if (this.recording) {
      const hint = this.netHint ?? this.hint;
      if (hint !== this.lastHint) {
        this.lastHint = hint;
        this.opts.recorder?.record({ type: "hint", text: hint });
      }
      if (this.alert !== this.lastAlert) {
        this.lastAlert = this.alert;
        this.opts.recorder?.record({ type: "alert", text: this.alert });
      }
    }
    if (this.closed) return;
    this.onSnapshot(this.snapshot());
  }
}
