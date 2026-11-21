import { AccessUnitAssembler, type AccessUnit } from "./access-unit";
import { KeyframeGate } from "./keyframe-gate";
import { NalSplitter } from "./nal";

/** One whole frame and the time its last byte arrived. */
export interface TimedFrame {
  au: AccessUnit;
  /** Arrival time (the caller's clock, in ms) of the datagram that carried the frame's last byte. */
  atMs: number;
}

/**
 * True when the first non-zero byte of the chunk is the 01 of a start code (two or more zeros before
 * it, counting zeros at the end of the previous chunk). Then the NAL unit that was open ended in the
 * previous chunk, since a NAL unit never ends in zero bytes.
 */
function opensWithStartCode(chunk: Uint8Array, zerosBefore: number): boolean {
  let zeros = zerosBefore;
  for (const b of chunk) {
    if (b !== 0) return b === 1 && zeros >= 2;
    zeros++;
  }
  return false;
}

/** How many zero bytes end the stream after this chunk, given how many ended it before. */
function trailingZeros(chunk: Uint8Array, zerosBefore: number): number {
  let n = 0;
  while (n < chunk.length && chunk[chunk.length - 1 - n] === 0) n++;
  return n === chunk.length ? zerosBefore + n : n;
}

/**
 * Turns timed H.264 datagrams into whole frames, each with the time its last byte arrived, which is
 * how giuseppi's reader (drone/, HMDL-46) times frames too. Frames before the first keyframe with
 * SPS and PPS are skipped and counted, since nothing can decode them.
 */
export class TimedFrameAssembler {
  private readonly splitter = new NalSplitter();
  private readonly units = new AccessUnitAssembler();
  private readonly gate = new KeyframeGate();
  /** Arrival time of the previous chunk; null before the first. */
  private prevAt: number | null = null;
  private zeros = 0;
  /** True once a NAL unit is open in the splitter, so the next start code closes one. */
  private open = false;
  /** When the last byte of the newest complete NAL unit arrived. */
  private lastNalAt = 0;
  /** Frames dropped because no keyframe with SPS and PPS had come yet. */
  skipped = 0;

  /** Add one datagram that arrived at atMs; returns the frames it completed, oldest first. */
  push(chunk: Uint8Array, atMs: number): TimedFrame[] {
    const closesInPrevious = this.open && this.prevAt !== null && opensWithStartCode(chunk, this.zeros);
    const nals = this.splitter.push(chunk);
    const out: TimedFrame[] = [];
    nals.forEach((nal, i) => this.addNal(nal, i === 0 && closesInPrevious ? this.prevAt! : atMs, out));
    if (!this.open && (nals.length > 0 || this.hasStartCode(chunk))) {
      this.open = true;
    }
    this.prevAt = atMs;
    this.zeros = trailingZeros(chunk, this.zeros);
    return out;
  }

  /** The stream ended: return the last frame, timed by the last datagram. */
  flush(): TimedFrame[] {
    const out: TimedFrame[] = [];
    for (const nal of this.splitter.flush()) this.addNal(nal, this.prevAt ?? 0, out);
    for (const au of this.units.flush()) this.emit(au, this.lastNalAt, out);
    this.open = false;
    return out;
  }

  /** Feed one NAL unit; a frame it completes ends with the previous NAL unit, so it gets that one's time. */
  private addNal(nal: Uint8Array, atMs: number, out: TimedFrame[]): void {
    for (const au of this.units.push(nal)) this.emit(au, this.lastNalAt, out);
    this.lastNalAt = atMs;
  }

  /** Pass a frame through the keyframe gate; a frame the gate holds back is counted as skipped. */
  private emit(au: AccessUnit, atMs: number, out: TimedFrame[]): void {
    const passed = this.gate.push(au);
    if (passed) out.push({ au: passed, atMs });
    else this.skipped++;
  }

  /** True when the chunk holds a start code anywhere (00 00 01), so a NAL unit is now open. */
  private hasStartCode(chunk: Uint8Array): boolean {
    for (let i = 0; i + 2 < chunk.length; i++) {
      if (chunk[i] === 0 && chunk[i + 1] === 0 && chunk[i + 2] === 1) return true;
    }
    return false;
  }
}
