import type { Sticks } from "@gjallarhorn/tello-core";

const BASE = 50;

/** Scale a -100..100 value by the speed limit percentage, rounded and clamped. */
function scale(v: number, maxPct: number): number {
  const r = Math.round((v * maxPct) / 100);
  return Math.max(-100, Math.min(100, r)) + 0; // + 0 turns -0 into 0
}

/** +1 when the plus key is down, -1 when the minus key is down, 0 when both or neither. */
function pair(down: ReadonlySet<string>, plus: string, minus: string): number {
  return (down.has(plus) ? 1 : 0) - (down.has(minus) ? 1 : 0);
}

/** Keyboard sticks: 50 per key, 100 with shift, then scaled by the speed limit. Opposite keys cancel. */
export function keyboardSticks(down: ReadonlySet<string>, shift: boolean, maxPct: number): Sticks {
  const mag = shift ? 100 : BASE;
  /** Stick value for one direction at the key magnitude, scaled by the speed limit. */
  const axis = (dir: number) => scale(dir * mag, maxPct);
  return {
    lr: axis(pair(down, "KeyD", "KeyA")),
    fb: axis(pair(down, "KeyW", "KeyS")),
    ud: axis(pair(down, "ArrowUp", "ArrowDown")),
    yaw: axis(pair(down, "ArrowRight", "ArrowLeft")),
  };
}

/** Apply deadzone and expo to one axis reading (-1..1): small values give 0, then blend a linear and a cubic curve. */
function shape(x: number, deadzone: number, expo: number): number {
  if (!Number.isFinite(x)) return 0;
  const a = Math.abs(x);
  if (a <= deadzone) return 0;
  const lin = Math.min(1, (a - deadzone) / (1 - deadzone));
  const out = (1 - expo) * lin + expo * lin ** 3;
  return Math.sign(x) * out;
}

const TRIGGER_DEADZONE = 0.05;
const LT = 6;
const RT = 7;

/** One trigger value (0..1) with a small deadzone removed and the rest stretched back to 0..1. */
function trigger(buttons: ReadonlyArray<{ value: number }>, i: number): number {
  const v = buttons[i]?.value ?? 0;
  if (!Number.isFinite(v)) return 0;
  const c = Math.max(0, Math.min(1, v));
  if (c <= TRIGGER_DEADZONE) return 0;
  return (c - TRIGGER_DEADZONE) / (1 - TRIGGER_DEADZONE);
}

/**
 * Xbox sticks (standard mapping): left X = left/right, left Y = forward/back (up = forward),
 * right X = yaw, right Y unused; RT = up, LT = down (both cancel). Linear by default.
 */
export function gamepadSticks(
  axes: readonly number[],
  buttons: ReadonlyArray<{ value: number }>,
  maxPct: number,
  deadzone = 0.15,
  expo = 0,
): Sticks {
  /** One axis after deadzone and expo shaping. */
  const ax = (i: number) => shape(axes[i] ?? 0, deadzone, expo);
  return {
    lr: scale(ax(0) * 100, maxPct),
    fb: scale(-ax(1) * 100, maxPct),
    yaw: scale(ax(2) * 100, maxPct),
    ud: scale((trigger(buttons, RT) - trigger(buttons, LT)) * 100, maxPct),
  };
}

/** The raw LT and RT values (0..1) from a pad's buttons. */
export function triggerValues(buttons: ReadonlyArray<{ value: number }>): [number, number] {
  return [buttons[LT]?.value ?? 0, buttons[RT]?.value ?? 0];
}

export const SPEED_KEY = "gj.maxPct";
export const SPEED_V2_KEY = "gj.maxPctV2";

/** Speed limit from storage: default 100; a stored 50 becomes 100 once (marker key gj.maxPctV2). */
export function loadSpeed(store: { getItem(k: string): string | null; setItem(k: string, v: string): void }): number {
  let value = 100;
  try {
    const raw = store.getItem(SPEED_KEY);
    const migrated = store.getItem(SPEED_V2_KEY) !== null;
    if (raw === "50" && !migrated) {
      store.setItem(SPEED_KEY, "100");
    } else if (raw !== null) {
      const n = Number(raw);
      if (Number.isInteger(n) && n >= 10 && n <= 100) value = n;
    }
  } catch {
    // storage unavailable: use the default
  }
  try {
    // the migration never runs again, whether or not it bumped anything this time
    store.setItem(SPEED_V2_KEY, "1");
  } catch {
    // storage unavailable
  }
  return value;
}

/** One D-pad step of the speed limit: +10 or -10, clamped to 10..100. */
export function stepSpeed(cur: number, dir: 1 | -1): number {
  return Math.max(10, Math.min(100, cur + dir * 10));
}

/** Whichever of two stick values is further from zero. */
function bigger(a: number, b: number): number {
  return Math.abs(b) > Math.abs(a) ? b : a;
}

/** Per axis, the value with the larger magnitude. */
export function combineSticks(a: Sticks, b: Sticks): Sticks {
  return { lr: bigger(a.lr, b.lr), fb: bigger(a.fb, b.fb), ud: bigger(a.ud, b.ud), yaw: bigger(a.yaw, b.yaw) };
}

/** True when all four sticks are at zero. */
export function isNeutral(s: Sticks): boolean {
  return s.lr === 0 && s.fb === 0 && s.ud === 0 && s.yaw === 0;
}

/** Which buttons went down or up between two polls. */
export function diffButtons(prev: boolean[], now: boolean[]): { pressed: number[]; released: number[] } {
  const pressed: number[] = [];
  const released: number[] = [];
  const n = Math.max(prev.length, now.length);
  for (let i = 0; i < n; i++) {
    const p = prev[i] ?? false;
    const c = now[i] ?? false;
    if (c && !p) pressed.push(i);
    else if (!c && p) released.push(i);
  }
  return { pressed, released };
}

/**
 * Input starts disarmed on every entry into the flying phase: keys already down are ignored until
 * released and pressed again, and the pad is ignored until its four axes have all been inside the
 * deadzone and both triggers released once. Call update() every frame.
 */
export class StickArming {
  private flying = false;
  private ignored = new Set<string>();
  private padArmed = true;
  private rearmRequested = false;
  private padKey: string | null | undefined = undefined;

  /** Treat the next flying frame like an entry into flying: ignore held keys, wait for the pad to rest. */
  rearm(): void {
    this.rearmRequested = true;
  }

  /** Work out which keys count, whether the pad counts, and whether the sticks are armed, for this frame. */
  update(
    flying: boolean,
    down: ReadonlySet<string>,
    axes: readonly number[] | null,
    deadzone = 0.15,
    padKey?: string | null,
    triggers: readonly number[] = [0, 0],
  ): { keys: Set<string>; padOk: boolean; armed: boolean } {
    if (flying && (!this.flying || this.rearmRequested)) {
      this.rearmRequested = false;
      this.ignored = new Set(down);
      this.padArmed = false;
    }
    this.flying = flying;
    if (padKey !== undefined && padKey !== this.padKey) {
      this.padKey = padKey;
      // a pad appearing, or the chosen pad changing, mid-flight must rest before its sticks count
      if (flying && padKey !== null) this.padArmed = false;
    }
    if (!flying) {
      this.rearmRequested = false;
      this.ignored.clear();
      this.padArmed = true;
      return { keys: new Set(down), padOk: true, armed: true };
    }
    for (const k of [...this.ignored]) if (!down.has(k)) this.ignored.delete(k);
    if (
      axes &&
      !this.padArmed &&
      [0, 1, 2, 3].every((i) => Math.abs(axes[i] ?? 0) <= deadzone) &&
      triggers.every((t) => t <= TRIGGER_DEADZONE)
    ) {
      this.padArmed = true;
    }
    const keys = new Set([...down].filter((k) => !this.ignored.has(k)));
    const padOk = axes === null || this.padArmed;
    return { keys, padOk, armed: this.ignored.size === 0 && padOk };
  }
}

/** The parts of a Gamepad the picker needs (a real Gamepad fits). */
export interface GamepadLike {
  index: number;
  id: string;
  mapping: string;
  connected: boolean;
}

export interface PadInfo {
  index: number;
  id: string;
  mapping: string;
  connected: boolean;
}

/** The connected pads from navigator.getGamepads(), nulls dropped. */
export function listPads(pads: ReadonlyArray<GamepadLike | null>): PadInfo[] {
  const out: PadInfo[] = [];
  for (const p of pads) {
    if (p && p.connected) out.push({ index: p.index, id: p.id, mapping: p.mapping, connected: true });
  }
  return out;
}

/**
 * Which pad to use: the preferred one if still connected with the standard mapping; else the first
 * standard pad whose id mentions "xbox"; else the first standard pad; else null.
 */
export function choosePad(list: readonly PadInfo[], preferredId: string | null): number | null {
  const std = list.filter((p) => p.connected && p.mapping === "standard");
  if (preferredId !== null) {
    const pref = std.find((p) => p.id === preferredId);
    if (pref) return pref.index;
  }
  const xbox = std.find((p) => p.id.toLowerCase().includes("xbox"));
  if (xbox) return xbox.index;
  return std[0]?.index ?? null;
}
