// Types and constants only (no Node imports), so the renderer type-check can reach the controller.
import type { UdpTransport } from "@gjallarhorn/tello-core";
import type { FlightEventInput } from "./flight-types";

/** The local port the raw video goes to (Johnny, 2026-11-15). Read with --relay-port 11112. */
export const DEFAULT_RELAY_PORT = 11112;

/** The track facts the MP4 needs before the first frame, read from the stream's SPS. */
export interface TrackInfo {
  /** For example "avc1.4d401f". */
  codec: string;
  width: number;
  height: number;
}

/** One frame for the file: Annex-B bytes, whether it is a keyframe, and its time and length in seconds. */
export interface Mp4Frame {
  data: Uint8Array;
  key: boolean;
  timestampS: number;
  durationS: number;
}

/** What VideoRecorder needs from a file writer; tests swap in a fake. */
export interface FrameWriter {
  add(frame: Mp4Frame): Promise<void>;
  finish(): Promise<void>;
  cancel(): Promise<void>;
}

/** What the video pipeline needs to start. */
export interface VideoPipelineOptions {
  transport: UdpTransport;
  /** The local port the drone's video arrives on (11111). */
  videoPort: number;
  relayPort: number;
  /** The MP4 to record into, or null to only relay (no flight log open). */
  mp4Path: string | null;
  log: (e: FlightEventInput) => void;
  /** The clock frames are timed with; the flight log uses Date.now too, so times line up. */
  now?: () => number;
  /** Builds the file writer; the default writes an MP4 with mediabunny. */
  makeWriter?: (path: string, track: TrackInfo) => FrameWriter;
}

/** Counts for the flight log and the screen. */
export interface VideoStats {
  frames: number;
  skipped: number;
  relayed: number;
  relayErrors: number;
  recordError: string | null;
}

/** A running video relay and recording, as the controller sees it. */
export interface RunningVideo {
  /** Stop listening, finish the file and close the relay; safe to call more than once. */
  stop(): Promise<VideoStats>;
}
