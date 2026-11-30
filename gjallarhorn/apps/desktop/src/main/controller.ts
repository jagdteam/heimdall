import type { CommandResult, TelloSession } from "@gjallarhorn/tello-core";
import { ControllerVideo } from "./controller-video";
import { LAND_FIRST, LAND_WAIT_MS, LAND_WHILE_TAKEOFF_HINT, LOST_LINK_WAIT_MS, RESET_BUSY } from "./controller-text";
import type { ActionResult, DroneMode, HoldSource, MarkResult, ProbeResult } from "./controller-types";
import { isUiAction, isUiSource, resetBlock } from "./flight-types";
import type { WifiStatus } from "./wifi-types";

export type {
  ActionResult,
  ControllerOptions,
  DroneEndpoint,
  DroneMode,
  LogEntry,
  HoldInfo,
  HoldSource,
  HoldState,
  HoldWhy,
  HomeInfo,
  HomeState,
  HomeWhy,
  MarkResult,
  ProbeResult,
  Snapshot,
} from "./controller-types";

/** Owns one TelloSession for the desktop UI and turns its events into snapshots. */
export class FlightController extends ControllerVideo {
  /** Stick input from the pilot. Four finite numbers, rounded and clamped to -100..100; anything else, or no session, is ignored. */
  setSticks(s: unknown): void {
    if (!this.session || typeof s !== "object" || s === null) return;
    const o = s as Record<string, unknown>;
    const v = [o.lr, o.fb, o.ud, o.yaw];
    if (!v.every((x) => typeof x === "number" && Number.isFinite(x))) return;
    // "+ 0" turns a -0 from rounding into a plain 0
    const c = (x: unknown) => Math.max(-100, Math.min(100, Math.round(x as number))) + 0;
    const sticks = { lr: c(o.lr), fb: c(o.fb), ud: c(o.ud), yaw: c(o.yaw) };
    this.cancelHoldOnSticks(sticks);
    this.session.setSticks(sticks);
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

  /** Writes the next numbered mark (1, 2, 3...) to the flight log. Log only: nothing is sent to the drone. */
  mark(): MarkResult {
    if (!this.recording) return { ok: false, message: "No flight is being recorded" };
    const n = ++this.markCount;
    this.opts.recorder?.record({ type: "mark", n });
    this.emit();
    return { ok: true, n };
  }

  /** Switch Hold on or off from the button, the pad's X or the H key. See ControllerHold. */
  hold(source: unknown): ActionResult {
    if (source !== "button" && source !== "pad" && source !== "key") return { ok: false, message: "Unknown source" };
    return this.toggleHold(source satisfies HoldSource);
  }

  /** Switch Home on or off from the button, the pad or the J key. See ControllerHome. */
  home(source: unknown): ActionResult {
    if (source !== "button" && source !== "pad" && source !== "key") return { ok: false, message: "Unknown source" };
    return this.toggleHome(source satisfies HoldSource);
  }

  /** Home mode reached the node: land through the normal land path (which also turns Home and Hold off). */
  protected override homeLand(): void {
    void this.land();
  }

  /** Turn Hold off because the window lost focus ("blur") or went hidden ("hidden"). Never turns Hold on; does nothing when it is off. */
  releaseHold(why: unknown): ActionResult {
    if (why !== "blur" && why !== "hidden") return { ok: false, message: "Unknown reason" };
    this.holdOff(why);
    return { ok: true };
  }

  /** Connect to the drone; a second call while one is running shares the same attempt. */
  connect(): Promise<CommandResult> {
    if (this.connecting) return this.connecting;
    const p = this.doConnect()
      .then((r) => {
        if (r.ok) this.autoStartVideo();
        return r;
      })
      .finally(() => {
        this.connecting = undefined;
      });
    this.connecting = p;
    return p;
  }

  /** Clear the loud alert (the pilot has read it). */
  dismissAlert(): void {
    if (this.alert === null) return;
    this.alert = null;
    this.emit();
  }

  /** Take a new Wi-Fi status from the app; nothing happens when it is the same as before. */
  setWifi(status: WifiStatus): void {
    if (JSON.stringify(status) === JSON.stringify(this.wifi)) return;
    this.wifi = { ...status };
    this.recordWifi();
    this.emit();
  }

  /** Switch between the pretend and the real drone; refused while resetting, possibly airborne or connected. */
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

  /** Close the session and the transport; only allowed on the ground. */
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

  /** The work of reset(): drop the session, wait out any connect in progress, then connect again. */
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

  /** Send takeoff through the session. */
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
    this.hopToken = token; // a manual land or emergency clears it, which cancels the landing step
    const r = await this.takeoff();
    if (this.hopToken !== token) return r;
    this.hopToken = null;
    if (!r.ok) return r;
    return this.land();
  }

  /** Land. With no usable session but a possibly airborne drone, send land straight to the socket. */
  land(): Promise<CommandResult> {
    this.hopToken = null;
    this.holdOff("land");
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
    this.holdOff("land");
    const sentAt = this.session?.landSentAtMs ?? null;
    const waited = sentAt === null ? 0 : Math.round((Date.now() - sentAt) / 1000);
    return this.act("land", (s) => s.retryLand(), `Land again (no answer for ${waited} s)`);
  }

  /** Emergency stop. With no usable session but a possibly airborne drone, send it straight to the socket. */
  emergency(): Promise<CommandResult> {
    this.hopToken = null;
    this.holdOff("emergency");
    if (this.mayBeAirborne && this.noSendingSession()) return this.rawSend("emergency");
    return this.act("emergency", (s) => s.emergency());
  }

  /** Ground-only questions to the drone; see probeGround. */
  probe(): Promise<ProbeResult> {
    return this.probeGround();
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

  /** The work of closeSafely(): land if needed, poll until the ground is confirmed or time runs out, then close. */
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

  /** True when nothing says the drone may be up and the last height is 0. */
  private onTheGround(): boolean {
    return !this.mayBeAirborne && (this.latest?.h ?? 0) === 0;
  }

  /** Shut the controller down once: stop the timer, drop listeners, close session and transport, stop the log. */
  async close(): Promise<void> {
    if (this.closed) return;
    this.closed = true;
    this.clearStateTimer();
    this.holdShutdown();
    await this.stopVideoPipeline();
    for (const u of this.unsubs) u();
    this.unsubs = [];
    await this.session?.close();
    await this.closeTransport();
    this.stopRecording();
  }

  /** Run one pilot action on the session; see runAction. */
  private act(
    text: string,
    run: (s: TelloSession) => Promise<CommandResult>,
    label?: string,
  ): Promise<CommandResult> {
    return this.runAction(text, run, label);
  }
}
