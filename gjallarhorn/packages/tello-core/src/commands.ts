import { TELLO_DEFAULTS } from "./defaults";

export type CommandKind = "control" | "flight" | "read";

export interface TelloCommand {
  /** Exact ASCII sent. */
  readonly text: string;
  readonly kind: CommandKind;
  /** Pre-emption rank: 0 normal, 1 land, 2 emergency. */
  readonly priority: 0 | 1 | 2;
  readonly timeoutMs: number;
  /** False only for rc. */
  readonly expectsReply: boolean;
}

export type ReadQuery =
  | "speed?"
  | "battery?"
  | "time?"
  | "height?"
  | "temp?"
  | "attitude?"
  | "baro?"
  | "acceleration?"
  | "tof?"
  | "wifi?";

const D = TELLO_DEFAULTS.commandTimeoutMs;
const L = TELLO_DEFAULTS.takeoffLandTimeoutMs;

/** Build a command that expects a reply. */
function make(text: string, kind: CommandKind, timeoutMs: number, priority: 0 | 1 | 2 = 0): TelloCommand {
  return { text, kind, priority, timeoutMs, expectsReply: true };
}

/** Return v if it is an integer in min..max, otherwise throw a RangeError that names the argument. */
function intInRange(name: string, arg: string, v: number, min: number, max: number): number {
  if (!Number.isInteger(v) || v < min || v > max) {
    throw new RangeError(`${name}: ${arg} must be an integer ${min}..${max}`);
  }
  return v;
}

/** Enter SDK mode; must be the first command. */
export const command = (): TelloCommand => make("command", "control", D);
/** Turn the video stream on. */
export const streamon = (): TelloCommand => make("streamon", "control", D);
/** Turn the video stream off. */
export const streamoff = (): TelloCommand => make("streamoff", "control", D);
/** Take off (a flight command with the longer takeoff timeout). */
export const takeoff = (): TelloCommand => make("takeoff", "flight", L);
/** Land; jumps the queue (priority 1). */
export const land = (): TelloCommand => make("land", "flight", L, 1);
/** Stop the motors at once; jumps the queue first (priority 2). */
export const emergency = (): TelloCommand => make("emergency", "flight", D, 2);

/** A move of 20..500 cm in the named direction. */
function move(name: string, cm: number): TelloCommand {
  return make(`${name} ${intInRange(name, "cm", cm, 20, 500)}`, "flight", L);
}
/** Move up by cm centimeters. */
export const up = (cm: number): TelloCommand => move("up", cm);
/** Move down by cm centimeters. */
export const down = (cm: number): TelloCommand => move("down", cm);
/** Move left by cm centimeters. */
export const left = (cm: number): TelloCommand => move("left", cm);
/** Move right by cm centimeters. */
export const right = (cm: number): TelloCommand => move("right", cm);
/** Move forward by cm centimeters. */
export const forward = (cm: number): TelloCommand => move("forward", cm);
/** Move back by cm centimeters. */
export const back = (cm: number): TelloCommand => move("back", cm);

/** Turn clockwise by 1..3600 degrees. */
export const cw = (deg: number): TelloCommand =>
  make(`cw ${intInRange("cw", "deg", deg, 1, 3600)}`, "flight", L);
/** Turn counter-clockwise by 1..3600 degrees. */
export const ccw = (deg: number): TelloCommand =>
  make(`ccw ${intInRange("ccw", "deg", deg, 1, 3600)}`, "flight", L);

/** Flip left, right, forward or back. */
export const flip = (dir: "l" | "r" | "f" | "b"): TelloCommand => make(`flip ${dir}`, "flight", L);

/** Set the flight speed, 10..100 cm/s. */
export const setSpeed = (cmPerS: number): TelloCommand =>
  make(`speed ${intInRange("speed", "cmPerS", cmPerS, 10, 100)}`, "control", D);

/** Ask the drone a question such as battery?. */
export const read = (q: ReadQuery): TelloCommand => make(q, "read", D);

/** Round a stick value, treat NaN as 0, and clamp it to -100..100. */
function stick(v: number): number {
  const r = Math.round(v);
  if (Number.isNaN(r)) return 0;
  return Math.max(-100, Math.min(100, r)) + 0; // + 0 turns -0 into 0
}

/** Stick input. Never throws: values are rounded and clamped to -100..100. */
export function rc(a: number, b: number, c: number, d: number): TelloCommand {
  return {
    text: `rc ${stick(a)} ${stick(b)} ${stick(c)} ${stick(d)}`,
    kind: "flight",
    priority: 0,
    timeoutMs: 0,
    expectsReply: false,
  };
}

/** The command text as ASCII bytes (each char code masked to 7 bits). */
export function encodeCommand(cmd: TelloCommand): Uint8Array {
  const out = new Uint8Array(cmd.text.length);
  for (let i = 0; i < cmd.text.length; i++) out[i] = cmd.text.charCodeAt(i) & 0x7f;
  return out;
}

/** Keep only printable ASCII (0x20..0x7E), then trim. Never throws. */
export function decodeReply(data: Uint8Array): string {
  let s = "";
  for (let i = 0; i < data.length; i++) {
    const b = data[i]!;
    if (b >= 0x20 && b <= 0x7e) s += String.fromCharCode(b);
  }
  return s.trim();
}
