import type { LinkStatus, Phase, SessionOptions, TelloState, UdpTransport } from "@gjallarhorn/tello-core";
import type { Recorder } from "./flight-types";
import type { WifiStatus } from "./wifi-types";
import type { TrackerSource } from "./tracker-types";
import type { RunningVideo, VideoPipelineOptions } from "./video-types";

/** Which drone the app talks to: the fake one on this machine or the real Tello. */
export type DroneMode = "pretend" | "real";

/** Where one drone (real or pretend) lives on the network. */
export interface DroneEndpoint {
  mode: DroneMode;
  droneIp: string;
  commandPort: number;
  /** Our own command socket port; 0 = any free port. */
  localCommandPort: number;
  statePort: number;
}

/** One line of the on-screen log. */
export interface LogEntry {
  /** HH:MM:SS, local time. */
  time: string;
  text: string;
}

/** Everything the UI needs to draw itself at one moment; the main process sends a new one on every change. */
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
  /** True while the video is relayed (and recorded when a flight log is open). */
  videoOn: boolean;
  /** True while the video is on and an MP4 is being written (a flight log is open). */
  videoRecording: boolean;
  /** Date.now() when the video went on; null while it is off. The timer counts from here. */
  videoSinceMs: number | null;
  /** The local port the video is relayed to. */
  relayPort: number;
  /** True while a flight log is open: the Mark control works only then. */
  recording: boolean;
  /** Hold mode: its state for the button, and why it is unavailable. */
  hold: HoldInfo;
  /** Home mode (HMDL-93): its state for the button, why it is unavailable, and the Set home board size. */
  home: HomeInfo;
}

/** Home mode as the button shows it: unavailable (see reason), off, or the step it is on. */
export type HomeState = "unavailable" | "off" | "face" | "search-turn" | "search-look" | "centre" | "check" | "approach" | "lost" | "landing";

export interface HomeInfo {
  state: HomeState;
  /** Why Home is unavailable; null otherwise. Never holds the tracker key. */
  reason: string | null;
  /** The board size in pixels Set home kept as the landing target; null for the default. */
  targetDs: number | null;
}

/** Why Home went off: any reason Hold goes off, Hold turned on, no beacon after a full circle, or an approach that ran too long. */
export type HomeWhy = HoldWhy | "hold" | "not-found" | "timeout";

/** Hold mode as the button shows it: unavailable (see reason), off, holding, or holding with no fresh camera message. */
export type HoldState = "unavailable" | "off" | "holding" | "no-camera";

export interface HoldInfo {
  state: HoldState;
  /** Why Hold is unavailable; null otherwise. Never holds the tracker key. */
  reason: string | null;
}

/** What turned Hold on: the on-screen button, the pad's X, or the H key. */
export type HoldSource = "button" | "pad" | "key";

/** Why Hold went off: the pilot's switch (the source), any stick touch, the window blurring or hiding, no camera for 2 s, emergency, land, link lost, or leaving the flying phase. */
export type HoldWhy = HoldSource | "blur" | "hidden" | "stick" | "camera" | "emergency" | "land" | "link" | "phase" | "home";

/** What the controller needs from the app that creates it. */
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
  /** The local port the raw video is relayed to. Default 11112. */
  relayPort?: number;
  /** The local port the drone's video arrives on. Default 11111 (the Tello's own). */
  videoPort?: number;
  /** Called with every parsed state packet and the mode it came from. Must not throw into flying. */
  onState?: (state: TelloState, mode: DroneMode) => void;
  /** Starts the video relay and recording (index.ts passes VideoPipeline). Without it the Video button is refused. */
  startVideo?: (o: VideoPipelineOptions) => RunningVideo;
  /** The beacon finder's verified messages on port 11114 (index.ts passes a second TrackerListener). Without it Home is unavailable. */
  beacon?: TrackerSource;
  /** The live tracker's verified messages (index.ts passes TrackerListener). Without it Hold is unavailable. */
  tracker?: TrackerSource;
}

/** The answer to a pilot action that has no data to return. */
export type ActionResult = { ok: true } | { ok: false; message: string };

/** The answer to Mark: the number of the mark just written to the flight log, or a refusal. */
export type MarkResult = { ok: true; n: number } | { ok: false; message: string };

/** The answer to the ground-only probe: each command with its reply, or a refusal. */
export type ProbeResult =
  | { ok: true; results: Array<{ command: string; reply: string }> }
  | { ok: false; message: string };
