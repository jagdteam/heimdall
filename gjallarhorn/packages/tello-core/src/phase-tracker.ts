import type { LinkStatus } from "./link";
import type { Phase } from "./session-types";

/** Holds the logical phase and the shown phase, and tells a callback whenever the shown one changes. */
export class PhaseTracker {
  private current: Phase = "idle";
  private visible: Phase = "idle";

  /** linkStatus is read lazily because the link monitor may not exist yet; onShown fires on every change of the shown phase. */
  constructor(
    private readonly linkStatus: () => LinkStatus,
    private readonly onShown: (phase: Phase) => void,
  ) {}

  /** Logical phase, never "lost". */
  get base(): Phase {
    return this.current;
  }

  /** Shown phase: "lost" while the link is lost (except idle/connecting). */
  get shown(): Phase {
    return this.visible;
  }

  /** sdk, takingoff, flying, landing: where control and read commands are allowed. */
  isActive(): boolean {
    const p = this.current;
    return p === "sdk" || p === "takingoff" || p === "flying" || p === "landing";
  }

  /** Set the logical phase and refresh the shown one. */
  set(p: Phase): void {
    this.current = p;
    this.recompute();
  }

  /** Work out the shown phase ("lost" overrides while the link is lost) and report it only when it changed. */
  recompute(): void {
    const lost = this.linkStatus() === "lost" && this.current !== "idle" && this.current !== "connecting";
    const next: Phase = lost ? "lost" : this.current;
    if (next === this.visible) return;
    this.visible = next;
    this.onShown(next);
  }
}
