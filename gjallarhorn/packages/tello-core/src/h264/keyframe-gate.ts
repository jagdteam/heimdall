import { makeAccessUnit, type AccessUnit } from "./access-unit";
import { nalType } from "./nal";

/**
 * Blocks access units until SPS + PPS and then a keyframe have been seen.
 * The first unit passed always carries SPS and PPS.
 */
export class KeyframeGate {
  private sps: Uint8Array | null = null;
  private pps: Uint8Array | null = null;
  private isOpen = false;

  /** True once the first keyframe with SPS and PPS has passed; from then on every unit goes through. */
  get open(): boolean {
    return this.isOpen;
  }

  /** Remember SPS and PPS; open at the first keyframe once both are known (adding remembered ones in front if the unit lacks them), and pass everything on after that. Returns null while closed. */
  push(au: AccessUnit): AccessUnit | null {
    if (this.isOpen) return au;
    let hasSps = false;
    let hasPps = false;
    for (const n of au.nals) {
      const t = nalType(n);
      if (t === 7) {
        this.sps = n;
        hasSps = true;
      } else if (t === 8) {
        this.pps = n;
        hasPps = true;
      }
    }
    if (!au.keyframe || !this.sps || !this.pps) return null;
    this.isOpen = true;
    if (hasSps && hasPps) return au;
    const head: Uint8Array[] = [];
    if (!hasSps) head.push(this.sps);
    if (!hasPps) head.push(this.pps);
    return makeAccessUnit([...head, ...au.nals]);
  }

  /** Close the gate again (e.g. after a stall). Remembered SPS/PPS are kept. */
  reset(): void {
    this.isOpen = false;
  }
}
