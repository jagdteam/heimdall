// Types only (no Node imports), so the renderer type-check can reach the controller.

export const UI_ACTIONS = [
  "connect",
  "takeoff",
  "takeoff-hold-start",
  "takeoff-hold-cancel",
  "land",
  "retry-land",
  "hop",
  "hop-hold-start",
  "hop-hold-cancel",
  "emergency",
  "emergency-hold-start",
  "emergency-hold-cancel",
  "disconnect",
  "reset",
  "confirm-ground",
  "set-mode",
  "find-wifi",
  "join-wifi",
  "dismiss-alert",
  "probe",
  "close-window",
  "speed-up",
  "speed-down",
  "video-on",
  "video-off",
] as const;
export type UiAction = (typeof UI_ACTIONS)[number];

export const UI_SOURCES = ["button", "key", "pointer", "window", "app", "gamepad"] as const;
export type UiSource = (typeof UI_SOURCES)[number];

/** True when v is one of the known pilot action names. */
export function isUiAction(v: unknown): v is UiAction {
  return typeof v === "string" && (UI_ACTIONS as readonly string[]).includes(v);
}
/** True when v is one of the known ways the pilot started an action. */
export function isUiSource(v: unknown): v is UiSource {
  return typeof v === "string" && (UI_SOURCES as readonly string[]).includes(v);
}

/**
 * Why Reset must be refused right now, or null when it is allowed. Shared by the controller and the view model.
 * Never allowed during takeoff; not while the link is OK and the drone may be airborne.
 */
export function resetBlock(phase: string, basePhase: string, mayBeAirborne: boolean): string | null {
  if (basePhase === "takingoff") return "Wait for takeoff to finish, or use Emergency";
  const linkOk = phase !== "lost" && basePhase !== "idle" && basePhase !== "connecting";
  const air = mayBeAirborne || basePhase === "flying" || basePhase === "landing";
  if (linkOk && air) return "Use Land or Emergency while the drone is flying";
  return null;
}

/** Four finite numbers lr, fb, ud, yaw (range is clamped later). */
export function isSticks(v: unknown): v is { lr: number; fb: number; ud: number; yaw: number } {
  if (typeof v !== "object" || v === null) return false;
  const o = v as Record<string, unknown>;
  return [o.lr, o.fb, o.ud, o.yaw].every((x) => typeof x === "number" && Number.isFinite(x));
}

export type FlightEvent = {
  /** ISO time with milliseconds. */
  t: string;
  /** Milliseconds since the recorder started. */
  ms: number;
} & (
  | { type: "session"; mode: string; droneIp: string; commandPort: number; statePort: number; appVersion: string }
  | { type: "ui"; action: UiAction; source: UiSource }
  | { type: "send"; port: number; text: string }
  | { type: "recv"; port: number; text: string; hex?: string }
  | { type: "rc"; count: number; last: string }
  | { type: "result"; command: string; ok: boolean; reason?: string; reply?: string; latencyMs: number }
  | { type: "state"; raw: string; [k: string]: unknown }
  | { type: "phase"; phase: string; basePhase: string }
  | { type: "link"; status: string }
  | { type: "wifi"; connected: boolean; ssid: string | null; signalPct: number | null }
  | { type: "hint" | "alert"; text: string | null }
  | { type: "error"; message: string }
  | { type: "log"; text: string; level: "info" | "error" }
  | { type: "motors-stopped"; reason: "crash" | "emergency" | "landed" }
  | { type: "mark"; n: number }
  | { type: "hold"; on: boolean; why: string }
  | { type: "home"; on: boolean; why: string; targetDs: number | null }
  | { type: "home-set"; targetDs: number }
  | { type: "home-step"; step: string }
  | { type: "video-start"; relayPort: number; file: string | null }
  | {
      /** The MP4's time 0 is this frame; epochMs is when its last byte arrived, on the same clock as `t`. */
      type: "video-first-frame";
      epochMs: number;
      file: string;
      codec: string;
      width: number;
      height: number;
    }
  | {
      type: "video-stop";
      frames: number;
      skipped: number;
      relayed: number;
      relayErrors: number;
      recordError: string | null;
    }
);

type DistributiveOmit<T, K extends PropertyKey> = T extends unknown ? Omit<T, K> : never;
export type FlightEventInput = DistributiveOmit<FlightEvent, "t" | "ms">;
export type SessionInfo = Omit<Extract<FlightEvent, { type: "session" }>, "t" | "ms" | "type">;

/** What the controller and the transport wrapper need from a recorder. */
export interface Recorder {
  start(session: SessionInfo): string;
  record(e: FlightEventInput): void;
  stop(): void;
  readonly path: string | null;
}
