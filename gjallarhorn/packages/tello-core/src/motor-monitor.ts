import type { TelloState } from "./state";

/** At least this many state packets must arrive in the frozen window, so a degraded link cannot trigger it. */
const MOTOR_STOP_MIN_PACKETS = 15;

/** Watches the state `time` field (motor-on seconds) to tell when it stopped counting, which means the motors stopped. */
export class MotorMonitor {
  /** Latest state `time` (motor-on seconds), when it last changed, and packets seen since then. */
  private time: number | null = null;
  private changedAt = 0;
  private packets = 0;

  /** Forget what was seen so far; used when a new takeoff or flight begins. */
  reset(): void {
    this.time = null;
    this.changedAt = Date.now();
    this.packets = 0;
  }

  /** Follow the state `time` field (motor-on seconds): when it last changed and how many packets since. */
  count(st: TelloState): void {
    const time = st.time;
    if (typeof time !== "number") return;
    this.packets++;
    if (time !== this.time) {
      this.time = time;
      this.changedAt = Date.now();
      this.packets = 1;
    }
  }

  /** True when `time` has stayed frozen for stopMs over enough packets: the motors are off. */
  isFrozen(stopMs: number): boolean {
    if (this.time === null) return false;
    if (Date.now() - this.changedAt < stopMs) return false;
    return this.packets >= MOTOR_STOP_MIN_PACKETS;
  }
}
