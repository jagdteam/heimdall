import type { Phase } from "@gjallarhorn/tello-core";
import type { Snapshot } from "../main/controller";
import { resetBlock } from "../main/flight-types";

export type StageTone = "neutral" | "busy" | "good" | "bad";

export interface ViewModel {
  stageLabel: string;
  stageTone: StageTone;
  connectEnabled: boolean;
  takeoffEnabled: boolean;
  landEnabled: boolean;
  /** "Land", "Land again" (no answer for a while) or "Landing after takeoff…" (deferred). */
  landLabel: string;
  /** True when the Land control should call retryLand() instead of land(). */
  landIsRetry: boolean;
  emergencyEnabled: boolean;
  /** Mark works only while a flight log is open. */
  markEnabled: boolean;
  /** Hold can be pressed: the tracker is available and the drone is flying, or Hold is on (so it can be switched off). */
  holdEnabled: boolean;
  /** The Hold button text: "Hold: Off", "Holding" or "Hold: No camera". */
  holdLabel: string;
  /** The Hold button tooltip: the reason when unavailable, the keys otherwise. */
  holdTitle: string;
  /** Home can be pressed: the beacon finder is available and the drone is flying, or Home is on (so it can be switched off). */
  homeEnabled: boolean;
  /** The Home button text: "Home: Off" or the step, such as "Home: centre". */
  homeLabel: string;
  /** The Home button tooltip: the reason when unavailable, the keys otherwise. */
  homeTitle: string;
  /** The Set home button text, with the kept board size when there is one. */
  setHomeLabel: string;
  showLostBanner: boolean;
  batteryText: string;
  heightText: string;
  linkText: string;
  connectLabel: string;
  connectedTone: boolean;
  disconnectEnabled: boolean;
  /** Reset (tear down and reconnect): not while the link is OK and the drone is taking off, flying or landing. */
  canReset: boolean;
  /** Show the "Drone is on the ground" pilot override: the drone may be airborne but the link is lost. */
  showConfirmGround: boolean;
  modeEnabled: boolean;
  modeLabel: string;
  showCustomIp: boolean;
  wifiText: string;
  wifiTone: StageTone;
  showJoinWifi: boolean;
  /** 0..1 of the 0 to 200 cm height rail. */
  heightPct: number;
}

const LABELS: Record<Phase, string> = {
  idle: "Not connected",
  connecting: "Connecting…",
  sdk: "Ready",
  takingoff: "Taking off…",
  flying: "Flying",
  landing: "Landing…",
  lost: "Connection lost",
};

const TONES: Record<Phase, StageTone> = {
  idle: "neutral",
  connecting: "busy",
  sdk: "good",
  takingoff: "busy",
  flying: "good",
  landing: "busy",
  lost: "bad",
};

/** Link wording for the screen: none before connecting, then good, weak or lost. */
function linkText(s: Snapshot): string {
  if (s.basePhase === "idle" || s.basePhase === "connecting") return "none";
  if (s.link === "ok") return "good";
  if (s.link === "degraded") return "weak";
  return "lost";
}

/** Wi-Fi line and its color: not needed for the pretend drone, otherwise based on whether the laptop is on the Tello network. */
function wifi(s: Snapshot): { text: string; tone: StageTone } {
  const w = s.wifi;
  if (s.mode === "pretend") return { text: "Wi-Fi: not needed (pretend drone)", tone: "neutral" };
  if (!w.supported) return { text: "Wi-Fi: unknown on this system", tone: "neutral" };
  if (w.onTello) return { text: `Wi-Fi: ${w.ssid} ✓`, tone: "good" };
  if (w.connected) return { text: `Wi-Fi: ${w.ssid} (not the drone)`, tone: "bad" };
  return { text: "Wi-Fi: not connected", tone: "bad" };
}

const PENDING_NAMES: Record<string, string> = {
  command: "Connect",
  takeoff: "Take off",
  land: "Land",
  emergency: "Emergency stop",
  hop: "Hop test",
};

const PENDING_AMBER_MS = 3000;
/** A land with no answer for this long may be retried by the pilot. Matches the session default. */
export const LAND_RETRY_MS = 4000;

/** The "Waiting for the drone" line for a pending action, or null when nothing is pending. */
export function pendingText(
  pending: Snapshot["pending"],
  nowMs: number,
): { text: string; amber: boolean } | null {
  if (!pending) return null;
  const ms = Math.max(0, nowMs - pending.sinceMs);
  const name = PENDING_NAMES[pending.command] ?? pending.command;
  return {
    text: `Waiting for the drone: ${name}… ${(ms / 1000).toFixed(1)} s`,
    amber: ms > PENDING_AMBER_MS,
  };
}

/** nowMs is the renderer's own clock, so "Land again" enables on time even when no new snapshot arrives. */
export function viewModel(s: Snapshot, nowMs: number = Date.now()): ViewModel {
  const base = s.basePhase;
  const w = wifi(s);
  const aloft = (s.heightCm ?? 0) > 0;
  const groundish = base === "idle" || base === "connecting" || base === "sdk";
  const old = s.stale ? " (old)" : "";
  const landWaitMs = s.landSentAtMs === null ? null : Math.max(0, nowMs - s.landSentAtMs);
  const landIsRetry = !s.landPending && base === "landing" && landWaitMs !== null && landWaitMs >= LAND_RETRY_MS;
  return {
    stageLabel: LABELS[s.phase],
    stageTone: TONES[s.phase],
    connectEnabled: base === "idle",
    takeoffEnabled: base === "sdk" && s.link !== "lost" && !aloft && !s.mayBeAirborne,
    landEnabled:
      !s.landPending &&
      (landIsRetry || base === "takingoff" || base === "flying" || (base === "sdk" && aloft) || (s.mayBeAirborne && groundish)),
    landLabel: s.landPending ? "Landing after takeoff…" : landIsRetry ? "Land again" : "Land",
    landIsRetry,
    emergencyEnabled:
      base === "takingoff" || base === "flying" || base === "landing" || (base === "sdk" && aloft) || s.mayBeAirborne,
    markEnabled: s.recording,
    holdEnabled: s.hold.state !== "unavailable",
    holdLabel: s.hold.state === "holding" ? "Holding" : s.hold.state === "no-camera" ? "Hold: No camera" : "Hold: Off",
    holdTitle:
      s.hold.state === "unavailable"
        ? `Hold is unavailable: ${s.hold.reason ?? "unknown reason"}`
        : "Hold the picture still while the sticks rest. Keyboard H, controller X.",
    homeEnabled: s.home.state !== "unavailable",
    homeLabel: s.home.state === "unavailable" || s.home.state === "off" ? "Home: Off" : `Home: ${s.home.state}`,
    homeTitle:
      s.home.state === "unavailable"
        ? `Home is unavailable: ${s.home.reason ?? "unknown reason"}`
        : "Fly back to the node's blinking LEDs and land. Any stick cancels. Keyboard J.",
    setHomeLabel: s.home.targetDs === null ? "Set home" : `Set home (${Math.round(s.home.targetDs)} px)`,
    showLostBanner: s.phase === "lost",
    batteryText: s.battery === null ? "–" : `${s.battery}%${old}`,
    heightText: s.heightCm === null ? "–" : `${s.heightCm} cm${old}`,
    linkText: linkText(s),
    connectLabel: base === "idle" ? "Connect" : base === "connecting" ? "Connecting…" : "✓ Connected",
    connectedTone: base !== "idle" && base !== "connecting",
    disconnectEnabled: base === "sdk" && !s.mayBeAirborne,
    canReset: resetBlock(s.phase, base, s.mayBeAirborne) === null,
    showConfirmGround: s.mayBeAirborne && (s.link === "lost" || s.motorsDown),
    modeEnabled: base === "idle" && !s.mayBeAirborne,
    showCustomIp: s.nonStandardIp,
    modeLabel: s.mode === "pretend" ? "PRETEND DRONE" : "REAL DRONE",
    wifiText: w.text,
    wifiTone: w.tone,
    showJoinWifi: s.mode === "real" && s.wifi.supported && !s.wifi.onTello && base === "idle",
    heightPct: Math.min(Math.max(s.heightCm ?? 0, 0), 200) / 200,
  };
}

/** What the video indicator shows: a light colour, its word, and the elapsed mm:ss while recording. */
export interface VideoIndicator {
  light: "grey" | "red";
  blink: boolean;
  label: "Recording" | "Live" | "Not recording";
  timer: string | null;
}

/** mm:ss for a number of ms (minutes keep counting past 59, so an hour reads 60:00). */
export function mmss(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(total / 60);
  const sec = total % 60;
  return `${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
}

/** Off: grey "Not recording". On with an MP4: blinking red "Recording" and a timer. On without one: red "Live". */
export function videoIndicator(s: Snapshot, nowMs: number = Date.now()): VideoIndicator {
  if (!s.videoOn) return { light: "grey", blink: false, label: "Not recording", timer: null };
  if (!s.videoRecording) return { light: "red", blink: false, label: "Live", timer: null };
  return { light: "red", blink: true, label: "Recording", timer: mmss(nowMs - (s.videoSinceMs ?? nowMs)) };
}
