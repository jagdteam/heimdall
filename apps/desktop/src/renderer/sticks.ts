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

  update(
    flying: boolean,
    down: ReadonlySet<string>,
    axes: readonly number[] | null,
    deadzone = 0.15,
  ): { keys: Set<string>; padOk: boolean; armed: boolean } {
    if (flying && !this.flying) {
      this.ignored = new Set(down);
      this.padArmed = false;
    }
    this.flying = flying;
    if (!flying) {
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
