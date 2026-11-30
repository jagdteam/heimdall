import type { CommandResult, TelloSession, TelloState, UdpTransport } from "@gjallarhorn/tello-core";
import type { ActionResult, ControllerOptions, DroneMode, HoldInfo, HoldWhy, HomeInfo, HomeWhy, LogEntry, Snapshot } from "./controller-types";
import { ERROR_EVENT_GAP_MS, MAX_LOG, STANDARD_IP, TAKEOFF_LONG_HINT } from "./controller-text";
import { DEFAULT_RELAY_PORT, type RunningVideo } from "./video-types";
import type { WifiStatus } from "./wifi-types";

/** Current local time as HH:MM:SS for the log. */
function clock(): string {
  const d = new Date();
  /** Two-digit zero padding for the clock parts. */
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

/**
 * The state and shared plumbing of the flight controller: what the UI shows, the log, recording and teardown.
 * The flight controller is a chain of classes, one file each (base, act, connect, probe, controller), so the
 * state is protected: only that chain can change it. Outside code sees it through snapshot() alone, so nothing
 * else can clear mayBeAirborne, the flag that blocks Disconnect, Reset and the mode switch while the drone may be up.
 */
export class ControllerBase {
  protected session: TelloSession | undefined;
  /** The one real (recording-wrapped) transport; outlives sessions so Reset keeps the bound command port. */
  protected transport: UdpTransport | undefined;
  protected mayBeAirborne = false;
  protected motorsDown = false;
  /** Consecutive fresh state packets with h == 0 seen outside the flying phases. */
  protected zeroStates = 0;
  protected lastErrorEventAt = 0;
  protected resetting: Promise<ActionResult> | undefined;
  protected connecting: Promise<CommandResult> | undefined;
  protected log: LogEntry[] = [];
  protected mode: DroneMode;
  protected wifi: WifiStatus = { supported: false, connected: false, ssid: null, onTello: false, signalPct: null };
  protected hint: string | null = null;
  /** Set by transport errors; kept apart so a successful command does not wipe it. */
  protected netHint: string | null = null;
  protected alert: string | null = null;
  protected stateTimer: ReturnType<typeof setTimeout> | undefined;
  protected closing: Promise<void> | undefined;
  protected latest: TelloState | null = null;
  protected unsubs: Array<() => void> = [];
  protected closed = false;
  protected recording = false;
  /** How many marks the current flight log has; starts at 0 for each new log. */
  protected markCount = 0;
  protected lastHint: string | null = null;
  protected lastAlert: string | null = null;
  /** Actions waiting for the drone, oldest first. */
  protected pending: Array<{ command: string; sinceMs: number }> = [];
  /** Identifies the running hop test while its takeoff is pending; null otherwise. */
  protected hopToken: object | null = null;
  /** Date.now() when the session entered takingoff; null otherwise. */
  protected takeoffSince: number | null = null;
  /** The running video relay and recording; null while the video is off. */
  protected video: RunningVideo | null = null;
  /** Whether the running video writes an MP4, and when it went on; reset when it stops. */
  protected videoRecording = false;
  protected videoSinceMs: number | null = null;

  /** Keep the options and the callback that receives every new snapshot; start in the chosen mode. */
  constructor(
    protected readonly opts: ControllerOptions,
    private readonly onSnapshot: (s: Snapshot) => void,
  ) {
    this.mode = opts.initialMode;
  }

  /** Build the picture of the app for the UI from the session and the controller's own state. */
  snapshot(): Snapshot {
    const s = this.session;
    const link = s?.link ?? "lost";
    return {
      phase: s?.phase ?? "idle",
      basePhase: s?.basePhase ?? "idle",
      link,
      battery: this.latest?.bat ?? null,
      heightCm: this.latest?.h ?? null,
      log: [...this.log], // copies so the UI cannot change our log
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
      videoOn: this.video !== null,
      videoRecording: this.video !== null && this.videoRecording,
      videoSinceMs: this.video !== null ? this.videoSinceMs : null,
      relayPort: this.opts.relayPort ?? DEFAULT_RELAY_PORT,
      recording: this.recording,
      hold: this.holdInfo(),
      home: this.homeInfo(),
    };
  }

  /** Hold mode for the snapshot; the Hold layer of the controller chain overrides this. */
  protected holdInfo(): HoldInfo {
    return { state: "unavailable", reason: "Hold is not set up" };
  }

  /** Turn Hold off and say why; the Hold layer overrides this. Does nothing when Hold is already off. */
  protected holdOff(_why: HoldWhy): void {}

  /** Home mode for the snapshot; the Home layer of the controller chain overrides this. */
  protected homeInfo(): HomeInfo {
    return { state: "unavailable", reason: "Home is not set up", targetDs: null };
  }

  /** Turn Home off and say why; the Home layer overrides this. Does nothing when Home is already off. */
  protected homeOff(_why: HomeWhy): void {}

  /** The "takeoff is slow" hint, once the takeoff has run longer than allowed; null otherwise. */
  private takeoffHint(): string | null {
    this.noteTakeoff();
    const since = this.takeoffSince;
    if (since === null) return null;
    return Date.now() - since > (this.opts.takeoffLongHintMs ?? 8000) ? TAKEOFF_LONG_HINT : null;
  }

  /** Remember when the takeoff began (or forget it once the phase moves on). */
  protected noteTakeoff(): void {
    if (this.session?.basePhase === "takingoff") this.takeoffSince ??= Date.now();
    else this.takeoffSince = null;
  }

  /** Set the sticky "may be airborne" flag when the phase or the last height says the drone could be up. */
  protected noteAirborne(): void {
    const b = this.session?.basePhase;
    if (b === "takingoff" || b === "flying" || b === "landing" || (this.latest?.h ?? 0) > 0) this.mayBeAirborne = true;
  }

  /** True when no session can send commands (none, idle or connecting). */
  protected noSendingSession(): boolean {
    const b = this.session?.basePhase;
    return b === undefined || b === "idle" || b === "connecting";
  }

  /** Add a line to the on-screen log (newest first, capped) and the flight log, then refresh the UI. */
  protected addLog(line: string, level: "info" | "error" = "info"): void {
    if (this.recording) this.opts.recorder?.record({ type: "log", text: line, level });
    this.log = [{ time: clock(), text: line }, ...this.log].slice(0, MAX_LOG);
    this.emit();
  }

  /** Record hint and alert changes in the flight log, then send the UI a fresh snapshot (unless closed). */
  protected emit(): void {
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

  /** Write the current Wi-Fi status to the flight log. */
  protected recordWifi(): void {
    const w = this.wifi;
    this.opts.recorder?.record({ type: "wifi", connected: w.connected, ssid: w.ssid, signalPct: w.signalPct });
  }

  /** Stop the flight log and tell the app where the file is; a failing callback is logged, not thrown. */
  protected stopRecording(): void {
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

  /** Cancel the "no status messages" timer if it is waiting. */
  protected clearStateTimer(): void {
    if (this.stateTimer !== undefined) clearTimeout(this.stateTimer);
    this.stateTimer = undefined;
  }

  /** Close the transport and forget it; a close error is ignored because we are shutting down anyway. */
  protected async closeTransport(): Promise<void> {
    const t = this.transport;
    this.transport = undefined;
    await t?.close().catch(() => {});
  }

  /** Closes the session and its flight log. The transport stays open unless closeTransport is true. */
  protected async discardSession(closeTransport = false): Promise<void> {
    this.clearStateTimer();
    this.holdOff("phase");
    await this.stopVideoPipeline();
    const session = this.session;
    for (const u of this.unsubs) u();
    this.unsubs = [];
    this.session = undefined;
    this.latest = null;
    await session?.close();
    this.stopRecording();
    if (closeTransport) await this.closeTransport();
  }

  /** Stop the video relay and finish its recording, if the video is on. The flight log is still open here. */
  protected async stopVideoPipeline(): Promise<void> {
    const video = this.video;
    this.video = null;
    this.videoRecording = false;
    this.videoSinceMs = null;
    if (video === null) return;
    const s = await video.stop();
    this.addLog(`Video off: ${s.frames} frames recorded, ${s.relayed} datagrams relayed`);
  }

  /** Turn a socket error into a hint and a log line; repeats within a second are shown but not logged again. */
  protected transportError(err: Error): void {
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
}
