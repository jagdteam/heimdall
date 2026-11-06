import type { Sticks } from "@gjallarhorn/tello-core";

const BASE = 50;

function scale(v: number, maxPct: number): number {
  const r = Math.round((v * maxPct) / 100);
  return Math.max(-100, Math.min(100, r)) + 0; // + 0 turns -0 into 0
}

function pair(down: ReadonlySet<string>, plus: string, minus: string): number {
  return (down.has(plus) ? 1 : 0) - (down.has(minus) ? 1 : 0);
}

/** Keyboard sticks: 50 per key, 100 with shift, then scaled by the speed limit. Opposite keys cancel. */
export function keyboardSticks(down: ReadonlySet<string>, shift: boolean, maxPct: number): Sticks {
  const mag = shift ? 100 : BASE;
  const axis = (dir: number) => scale(dir * mag, maxPct);
  return {
    lr: axis(pair(down, "KeyD", "KeyA")),
    fb: axis(pair(down, "KeyW", "KeyS")),
    ud: axis(pair(down, "ArrowUp", "ArrowDown")),
    yaw: axis(pair(down, "ArrowRight", "ArrowLeft")),
  };
}

function shape(x: number, deadzone: number, expo: number): number {
  if (!Number.isFinite(x)) return 0;
  const a = Math.abs(x);
  if (a <= deadzone) return 0;
  const lin = Math.min(1, (a - deadzone) / (1 - deadzone));
  const out = (1 - expo) * lin + expo * lin ** 3;
  return Math.sign(x) * out;
}

/** Xbox sticks, Mode 2 (standard mapping): left X yaw, left Y up/down, right X left/right, right Y forward/back. */
export function gamepadSticks(axes: readonly number[], maxPct: number, deadzone = 0.15, expo = 0.3): Sticks {
  const ax = (i: number) => shape(axes[i] ?? 0, deadzone, expo);
  return {
    yaw: scale(ax(0) * 100, maxPct),
    ud: scale(-ax(1) * 100, maxPct),
    lr: scale(ax(2) * 100, maxPct),
    fb: scale(-ax(3) * 100, maxPct),
  };
}

function bigger(a: number, b: number): number {
  return Math.abs(b) > Math.abs(a) ? b : a;
}

/** Per axis, the value with the larger magnitude. */
export function combineSticks(a: Sticks, b: Sticks): Sticks {
  return { lr: bigger(a.lr, b.lr), fb: bigger(a.fb, b.fb), ud: bigger(a.ud, b.ud), yaw: bigger(a.yaw, b.yaw) };
}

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
 * deadzone once. Call update() every frame.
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

  update(
    flying: boolean,
    down: ReadonlySet<string>,
    axes: readonly number[] | null,
    deadzone = 0.15,
    padKey?: string | null,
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
    if (axes && !this.padArmed && [0, 1, 2, 3].every((i) => Math.abs(axes[i] ?? 0) <= deadzone)) {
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
