import type dgram from "node:dgram";

/** Largest video datagram the real Tello sends, in bytes. */
const VIDEO_DATAGRAM = 1460;

/**
 * Split an Annex-B stream into frame-sized segments (one tick each). A segment
 * starts at an AUD, at SPS/PPS/SEI after a slice, or at a slice whose
 * first_mb_in_slice is 0 (top bit of the byte after the NAL header) once the
 * current segment already holds a slice. Local scanner; no tello-core import.
 */
export function splitFrames(data: Uint8Array): Uint8Array[] {
  const starts: number[] = [];
  for (let i = 0; i + 3 < data.length; i++) {
    if (data[i] === 0 && data[i + 1] === 0 && data[i + 2] === 1) starts.push(i);
  }
  const frames: Uint8Array[] = [];
  let segStart = starts[0] ?? 0;
  let hasSlice = false;
  for (const at of starts) {
    const t = (data[at + 3] ?? 0) & 0x1f; // NAL unit type is the low 5 bits of the byte after the start code
    const slice = t === 1 || t === 5;
    const newFrame =
      hasSlice &&
      (t === 9 || t === 6 || t === 7 || t === 8 || (slice && ((data[at + 4] ?? 0) & 0x80) !== 0));
    if (newFrame) {
      // Include a leading zero byte of a 4-byte start code in the next segment.
      const cut = at > 0 && data[at - 1] === 0 ? at - 1 : at;
      frames.push(data.subarray(segStart, cut));
      segStart = cut;
      hasSlice = false;
    }
    if (slice) hasSlice = true;
  }
  if (segStart < data.length) frames.push(data.subarray(segStart));
  return frames;
}

/** Replays the frames of a video clip in a loop, one frame per tick, as datagrams of at most 1460 bytes. */
export class VideoStreamer {
  private timer: ReturnType<typeof setInterval> | undefined;
  private index = 0;

  /** isClosed lets the owner stop all sending once it has shut down. */
  constructor(
    private readonly sock: dgram.Socket,
    private readonly frames: Uint8Array[],
    private readonly sendPort: number,
    private readonly fps: number,
    private readonly isClosed: () => boolean,
  ) {}

  /** Start sending to the given address; does nothing if already running or there are no frames. */
  start(address: string): void {
    if (this.timer || this.frames.length === 0) return;
    this.timer = setInterval(() => {
      if (this.isClosed()) return;
      const frame = this.frames[this.index]!;
      this.index = (this.index + 1) % this.frames.length;
      for (let off = 0; off < frame.length; off += VIDEO_DATAGRAM) {
        this.sock.send(frame.subarray(off, Math.min(off + VIDEO_DATAGRAM, frame.length)), this.sendPort, address);
      }
    }, 1000 / this.fps);
  }

  /** Stop sending. */
  stop(): void {
    if (this.timer) clearInterval(this.timer);
    this.timer = undefined;
  }
}
