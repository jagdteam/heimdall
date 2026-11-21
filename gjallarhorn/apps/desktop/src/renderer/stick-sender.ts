import type { Sticks } from "@gjallarhorn/tello-core";
import { isNeutral } from "./sticks";

/** How often a held, unchanged stick is re-sent; well inside the core's 250 ms stale-input rule. */
export const RESEND_MS = 100;

/** True when two stick readings are identical on all four axes. */
function same(a: Sticks, b: Sticks): boolean {
  return a.lr === b.lr && a.fb === b.fb && a.ud === b.ud && a.yaw === b.yaw;
}

/**
 * Decides when stick values go over IPC. Call update() often (every frame).
 * Sends on change; re-sends non-neutral values every RESEND_MS; sends neutral once, then stops.
 */
export class StickSender {
  private last: Sticks = { lr: 0, fb: 0, ud: 0, yaw: 0 };
  private lastAt = 0;

  /** Keep the send function and a clock (replaceable for tests). */
  constructor(
    private readonly send: (s: Sticks) => void,
    private readonly now: () => number = Date.now,
  ) {}

  /** Send the sticks if they changed, or if they are non-neutral and RESEND_MS has passed since the last send. */
  update(s: Sticks): void {
    const t = this.now();
    const changed = !same(s, this.last);
    const due = !isNeutral(s) && t - this.lastAt >= RESEND_MS;
    if (!changed && !due) return;
    this.last = { ...s };
    this.lastAt = t;
    this.send({ ...s });
  }
}
