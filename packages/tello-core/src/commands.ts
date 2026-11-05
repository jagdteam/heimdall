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

function make(text: string, kind: CommandKind, timeoutMs: number, priority: 0 | 1 | 2 = 0): TelloCommand {
  return { text, kind, priority, timeoutMs, expectsReply: true };
}

function intInRange(name: string, arg: string, v: number, min: number, max: number): number {
  if (!Number.isInteger(v) || v < min || v > max) {
    throw new RangeError(`${name}: ${arg} must be an integer ${min}..${max}`);
  }
  return v;
}

export const command = (): TelloCommand => make("command", "control", D);
export const streamon = (): TelloCommand => make("streamon", "control", D);
export const streamoff = (): TelloCommand => make("streamoff", "control", D);
export const takeoff = (): TelloCommand => make("takeoff", "flight", L);
export const land = (): TelloCommand => make("land", "flight", L, 1);
export const emergency = (): TelloCommand => make("emergency", "flight", D, 2);

function move(name: string, cm: number): TelloCommand {
  return make(`${name} ${intInRange(name, "cm", cm, 20, 500)}`, "flight", L);
}
export const up = (cm: number): TelloCommand => move("up", cm);
export const down = (cm: number): TelloCommand => move("down", cm);
export const left = (cm: number): TelloCommand => move("left", cm);
export const right = (cm: number): TelloCommand => move("right", cm);
export const forward = (cm: number): TelloCommand => move("forward", cm);
export const back = (cm: number): TelloCommand => move("back", cm);

export const cw = (deg: number): TelloCommand =>
  make(`cw ${intInRange("cw", "deg", deg, 1, 3600)}`, "flight", L);
export const ccw = (deg: number): TelloCommand =>
  make(`ccw ${intInRange("ccw", "deg", deg, 1, 3600)}`, "flight", L);

export const flip = (dir: "l" | "r" | "f" | "b"): TelloCommand => make(`flip ${dir}`, "flight", L);

export const setSpeed = (cmPerS: number): TelloCommand =>
  make(`speed ${intInRange("speed", "cmPerS", cmPerS, 10, 100)}`, "control", D);

export const read = (q: ReadQuery): TelloCommand => make(q, "read", D);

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
