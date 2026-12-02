import { EncodedPacket, EncodedVideoPacketSource, FilePathTarget, Mp4OutputFormat, Output } from "mediabunny";
import type { FrameWriter, Mp4Frame, TrackInfo } from "./video-types";

/**
 * Writes H.264 frames to an MP4 file with mediabunny. The file is fragmented, so everything up to
 * the last fragment can still be read if the app stops before finish().
 */
export class Mp4Writer implements FrameWriter {
  private readonly output: Output;
  private readonly source = new EncodedVideoPacketSource("avc");
  private started: Promise<void> | null = null;
  private first = true;

  /** Set up the file and its one video track; nothing is written until the first frame. */
  constructor(
    path: string,
    private readonly track: TrackInfo,
  ) {
    this.output = new Output({
      format: new Mp4OutputFormat({ fastStart: "fragmented" }),
      // Not chunked: the default holds up to 16 MiB in memory before any byte reaches the disk.
      target: new FilePathTarget(path, { chunked: false }),
    });
    this.output.addVideoTrack(this.source);
  }

  /** Add one frame. The first carries the decoder config; mediabunny takes SPS and PPS from its Annex-B bytes. */
  async add(frame: Mp4Frame): Promise<void> {
    this.started ??= this.output.start();
    await this.started;
    const packet = new EncodedPacket(frame.data, frame.key ? "key" : "delta", frame.timestampS, frame.durationS);
    if (this.first) {
      this.first = false;
      const { codec, width, height } = this.track;
      await this.source.add(packet, { decoderConfig: { codec, codedWidth: width, codedHeight: height } });
    } else {
      await this.source.add(packet);
    }
  }

  /** Write the last fragment and close the file. */
  async finish(): Promise<void> {
    if (this.started === null) return this.cancel();
    await this.started;
    await this.output.finalize();
  }

  /** Close the file without finishing it, for when no frame ever came or writing failed. */
  async cancel(): Promise<void> {
    await this.output.cancel();
  }
}
