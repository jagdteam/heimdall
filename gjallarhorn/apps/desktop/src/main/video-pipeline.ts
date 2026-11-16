import { TimedFrameAssembler } from "@gjallarhorn/tello-core";
import { VideoRecorder } from "./video-recorder";
import { VideoRelay } from "./video-relay";
import type { RunningVideo, VideoPipelineOptions, VideoStats } from "./video-types";

/**
 * The video side of a session: each datagram from the drone is relayed first, untouched, so the
 * vision code gets it with no added delay, then cut into timed frames for the recording.
 */
export class VideoPipeline implements RunningVideo {
  private readonly relay: VideoRelay;
  private readonly frames = new TimedFrameAssembler();
  private readonly recorder: VideoRecorder | null;
  private readonly now: () => number;
  private unsub: (() => void) | null;
  private stopping: Promise<VideoStats> | null = null;

  /** Open the relay and start listening on the video port at once. */
  constructor(private readonly opts: VideoPipelineOptions) {
    this.now = opts.now ?? Date.now;
    this.relay = new VideoRelay(opts.relayPort);
    this.recorder =
      opts.mp4Path === null ? null : new VideoRecorder({ path: opts.mp4Path, log: opts.log, makeWriter: opts.makeWriter });
    this.unsub = opts.transport.onMessage(opts.videoPort, (data) => this.onDatagram(data));
    opts.log({ type: "video-start", relayPort: opts.relayPort, file: opts.mp4Path });
  }

  /** Relay one datagram, then pass it on to be cut into frames for the recording. */
  private onDatagram(data: Uint8Array): void {
    const at = this.now();
    this.relay.send(data);
    for (const f of this.frames.push(data, at)) this.recorder?.add(f);
  }

  /** The counts so far. */
  stats(): VideoStats {
    return {
      frames: this.recorder?.frames ?? 0,
      skipped: this.frames.skipped,
      relayed: this.relay.sent,
      relayErrors: this.relay.errors,
      recordError: this.recorder?.error ?? null,
    };
  }

  /** Stop listening, finish the file, close the relay and log the counts. Safe to call more than once. */
  stop(): Promise<VideoStats> {
    this.stopping ??= this.doStop();
    return this.stopping;
  }

  /** The work of stop(). */
  private async doStop(): Promise<VideoStats> {
    this.unsub?.();
    this.unsub = null;
    for (const f of this.frames.flush()) this.recorder?.add(f);
    await this.recorder?.finish();
    await this.relay.close();
    const stats = this.stats();
    this.opts.log({ type: "video-stop", ...stats });
    return stats;
  }
}
