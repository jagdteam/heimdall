const TICK_MS = 16;

export interface HoldToFireOptions {
  /** Default 1000. */
  holdMs?: number;
  onFire: () => void;
  onProgress?: (p: number) => void;
  onCancel?: () => void;
}

/** Fires once when begin() has been held for holdMs without end(). */
export class HoldToFire {
  private readonly holdMs: number;
  private startedAt = 0;
  private tick: ReturnType<typeof setInterval> | undefined;
  private fireTimer: ReturnType<typeof setTimeout> | undefined;
  private active = false;

  constructor(private readonly opts: HoldToFireOptions) {
    this.holdMs = opts.holdMs ?? 1000;
  }

  get holding(): boolean {
    return this.active;
  }

  begin(): void {
    if (this.active) return;
    this.active = true;
    this.startedAt = Date.now();
    this.tick = setInterval(() => {
      const p = Math.min(1, (Date.now() - this.startedAt) / this.holdMs);
      this.opts.onProgress?.(p);
    }, TICK_MS);
    this.fireTimer = setTimeout(() => {
      this.stopTimers();
      this.active = false;
      this.opts.onFire();
      this.opts.onProgress?.(0);
    }, this.holdMs);
  }

  end(): void {
    if (!this.active) return;
    this.stopTimers();
    this.active = false;
    this.opts.onCancel?.();
    this.opts.onProgress?.(0);
  }

  private stopTimers(): void {
    if (this.tick !== undefined) clearInterval(this.tick);
    if (this.fireTimer !== undefined) clearTimeout(this.fireTimer);
    this.tick = undefined;
    this.fireTimer = undefined;
  }
}
