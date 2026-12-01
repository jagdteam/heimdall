import type { Sticks } from "@gjallarhorn/tello-core";
import type { Snapshot } from "../main/controller";

/** What the UI shows before the main process sends the first snapshot. */
export const INITIAL: Snapshot = {
  phase: "idle",
  basePhase: "idle",
  link: "lost",
  battery: null,
  heightCm: null,
  log: [],
  droneIp: "",
  mode: "real",
  wifi: { supported: false, connected: false, ssid: null, onTello: false, signalPct: null },
  hint: null,
  stale: false,
  nonStandardIp: false,
  alert: null,
  logPath: null,
  pending: null,
  landPending: false,
  landSentAtMs: null,
  stickArmEpoch: 0,
  mayBeAirborne: false,
  motorsDown: false,
  videoOn: false,
  videoRecording: false,
  videoSinceMs: null,
  relayPort: 11112,
  recording: false,
  hold: { state: "unavailable", reason: "Not connected" },
  home: { state: "unavailable", reason: "Not connected", targetDs: null },
};

/** All four sticks centred: the drone hovers. */
export const NEUTRAL: Sticks = { lr: 0, fb: 0, ud: 0, yaw: 0 };
/** Keyboard keys that steer the drone. */
export const KEY_CODES = new Set(["KeyW", "KeyS", "KeyA", "KeyD", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"]);
/** The arrow keys, whose default page scrolling must be blocked. */
export const ARROWS = new Set(["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"]);

/** Buttons shown as lights: A, B, LB, RB, D-pad up/down (standard mapping indexes 0, 1, 4, 5, 12, 13). */
export const LIGHTS: Array<[string, number]> = [
  ["A", 0],
  ["B", 1],
  ["LB", 4],
  ["RB", 5],
  ["D-up", 12],
  ["D-down", 13],
  ["Y", 3],
  ["X", 2],
];

/** The gamepad button that writes a mark (Y, standard mapping index 3). */
export const MARK_BUTTON = 3;

/** The gamepad button that switches Hold on or off (X, standard mapping index 2). */
export const HOLD_BUTTON = 2;

/** The gamepad button that starts Home mode, like the J key (Menu, standard mapping index 9). */
export const HOME_BUTTON = 9;

/** The help table: action, keyboard key, Xbox controller control. */
export const MAPPING: Array<[string, string, string]> = [
  ["Forward / back", "W / S", "Left stick up / down"],
  ["Left / right", "A / D", "Left stick left / right"],
  ["Up / down", "Arrow up / down", "RT up / LT down"],
  ["Turn", "Arrow left / right", "Right stick left / right"],
  ["Faster", "Hold Shift", "Push the stick further"],
  ["Speed limit", "Slider", "D-pad up / down (10% steps)"],
  ["Take off", "Hold the button 1 s", "Hold A 1 s"],
  ["Land", "Space", "B"],
  ["Emergency", "Hold Esc 0.5 s", "Hold LB + RB 0.5 s"],
  ["Mark (drift check)", "M", "Y"],
  ["Hold (drift)", "H", "X"],
  ["Home (fly back to the board)", "J", "Menu"],
];
