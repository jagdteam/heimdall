const TICK_MS = 16;

export interface HoldToConfirmOptions {
  /** Default 1000. */
  holdMs?: number;
  onConfirm: () => void;
  onProgress?: (p: number) => void;
  onCancel?: () => void;
}

/** Confirms once when begin() has been held for holdMs without end(). */
export class HoldToConfirm {
  private readonly holdMs: number;
  private startedAt = 0;
  private tick: ReturnType<typeof setInterval> | undefined;
  private confirmTimer: ReturnType<typeof setTimeout> | undefined;
  private active = false;

  /** Use the given hold time, or 1000 ms when none is given. */
  constructor(private readonly opts: HoldToConfirmOptions) {
    this.holdMs = opts.holdMs ?? 1000;
  }

  /** True from begin() until the hold confirms or is cancelled. */
  get holding(): boolean {
    return this.active;
  }

  /** Start the hold: report progress every 16 ms and confirm once holdMs has passed. Does nothing if already holding. */
  begin(): void {
    if (this.active) return;
    this.active = true;
    this.startedAt = Date.now();
    this.tick = setInterval(() => {
      const p = Math.min(1, (Date.now() - this.startedAt) / this.holdMs);
      this.opts.onProgress?.(p);
    }, TICK_MS);
    this.confirmTimer = setTimeout(() => {
      this.stopTimers();
      this.active = false;
      this.opts.onConfirm();
      this.opts.onProgress?.(0);
    }, this.holdMs);
  }

  /** Let go early: stop the timers, report the cancel and reset progress to 0. Does nothing if not holding. */
  end(): void {
    if (!this.active) return;
    this.stopTimers();
    this.active = false;
    this.opts.onCancel?.();
    this.opts.onProgress?.(0);
  }

  /** Stop the progress and confirm timers. */
  private stopTimers(): void {
    if (this.tick !== undefined) clearInterval(this.tick);
    if (this.confirmTimer !== undefined) clearTimeout(this.confirmTimer);
    this.tick = undefined;
    this.confirmTimer = undefined;
  }
}

/** Emergency is held 0.5 s (the pilot let go of the old 1 s hold early in a real emergency). Takeoff, Reset and ground-confirm stay 1 s. */
export const EMERGENCY_HOLD_MS = 500;

/** The one way to build an Emergency hold: button, Esc and LB+RB all go through it. */
export function createEmergencyHold(opts: Omit<HoldToConfirmOptions, "holdMs">): HoldToConfirm {
  return new HoldToConfirm({ ...opts, holdMs: EMERGENCY_HOLD_MS });
}
