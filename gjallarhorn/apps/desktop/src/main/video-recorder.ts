import { avcCodecString, nalType, parseSps, type TimedFrame } from "@gjallarhorn/tello-core";
import type { FlightEventInput } from "./flight-types";
import { Mp4Writer } from "./mp4-writer";
import type { FrameWriter, TrackInfo } from "./video-types";

/** Used for the last frame's length, which no next frame tells us: the Tello's 30 frames a second. */
const LAST_FRAME_MS = 1000 / 30;

/** How the recorder reaches the file and the flight log; tests pass a fake writer. */
export interface VideoRecorderOptions {
  /** The MP4 file to write. */
  path: string;
  /** Writes one line to the flight log. */
  log: (e: FlightEventInput) => void;
  /** Builds the file writer; the default writes an MP4 with mediabunny. */
  makeWriter?: (path: string, track: TrackInfo) => FrameWriter;
}

/**
 * Writes one flight's frames to an MP4, each at the time its last byte arrived, counted from the first
 * frame. The flight log gets that first frame's wall-clock time, so frame times line up with state
 * lines. A frame is written once the next one arrives, since that gives its length. A failure stops
 * the recording and goes in the flight log; it never stops the relay or the flight.
 */
export class VideoRecorder {
  /** Frames handed to the writer. */
  frames = 0;
  /** Why the recording stopped early, or null. */
  error: string | null = null;
  private writer: FrameWriter | null = null;
  private pending: TimedFrame | null = null;
  private firstAt = 0;
  private queue: Promise<void> = Promise.resolve();
  private readonly makeWriter: (path: string, track: TrackInfo) => FrameWriter;

  /** Keep the options; the file is opened at the first frame, once its SPS gives the size. */
  constructor(private readonly opts: VideoRecorderOptions) {
    this.makeWriter = opts.makeWriter ?? ((path, track) => new Mp4Writer(path, track));
  }

  /** Take the next frame; the one before it is written now that its length is known. */
  add(frame: TimedFrame): void {
    if (this.error !== null) return;
    if (this.writer === null && !this.open(frame)) return;
    if (this.pending) this.write(this.pending, frame.atMs);
    this.pending = frame;
  }

  /** Write the last frame and close the file. Safe to call more than once. */
  async finish(): Promise<void> {
    if (this.pending) this.write(this.pending, this.pending.atMs + LAST_FRAME_MS);
    this.pending = null;
    await this.queue;
    const writer = this.writer;
    this.writer = null;
    if (writer === null || this.error !== null) return;
    try {
      await writer.finish();
    } catch (err) {
      this.fail(err);
    }
  }

  /** Open the file from the first frame's SPS and log that frame's wall-clock time. False if it cannot. */
  private open(frame: TimedFrame): boolean {
    try {
      const sps = frame.au.nals.find((n) => nalType(n) === 7);
      if (!sps) throw new Error("the first frame has no SPS");
      const info = parseSps(sps);
      const track = { codec: avcCodecString(info), width: info.width, height: info.height };
      this.writer = this.makeWriter(this.opts.path, track);
      this.firstAt = frame.atMs;
      this.opts.log({ type: "video-first-frame", epochMs: frame.atMs, file: this.opts.path, ...track });
      return true;
    } catch (err) {
      this.fail(err);
      return false;
    }
  }

  /** Queue one frame for the writer, lasting until nextAt; writes stay in order. */
  private write(frame: TimedFrame, nextAt: number): void {
    const writer = this.writer;
    if (writer === null) return;
    this.frames++;
    const data = {
      data: frame.au.data,
      key: frame.au.keyframe,
      timestampS: (frame.atMs - this.firstAt) / 1000,
      durationS: Math.max(0, nextAt - frame.atMs) / 1000,
    };
    this.queue = this.queue.then(() => (this.error === null ? writer.add(data) : undefined)).catch((err) => this.fail(err));
  }

  /** Stop recording for good: note why in the flight log once and drop the file. */
  private fail(err: unknown): void {
    if (this.error !== null) return;
    this.error = err instanceof Error ? err.message : String(err);
    this.opts.log({ type: "error", message: `Video recording stopped: ${this.error}` });
    const writer = this.writer;
    this.writer = null;
    void writer?.cancel().catch(() => {});
  }
}
