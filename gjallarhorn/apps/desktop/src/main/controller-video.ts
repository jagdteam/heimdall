import { TELLO_DEFAULTS } from "@gjallarhorn/tello-core";
import { ControllerProbe } from "./controller-probe";
import type { ActionResult } from "./controller-types";
import { DEFAULT_RELAY_PORT } from "./video-types";

/** How long to wait before the one retry of the automatic video start. */
const AUTO_VIDEO_RETRY_MS = 2000;

/**
 * The flight log's path with .mp4 in place of .jsonl, so a flight's video sits next to its log. The nth
 * Video press in one flight (n > 1) gets "-n" before .mp4, so it never overwrites an earlier recording.
 */
export function mp4PathFor(logPath: string | null, n = 1): string | null {
  if (logPath === null) return null;
  const stem = logPath.endsWith(".jsonl") ? logPath.slice(0, -".jsonl".length) : logPath;
  return n > 1 ? `${stem}-${n}.mp4` : `${stem}.mp4`;
}

/**
 * The flight controller's Video button: streamon, then relay the video to the vision code and record
 * it next to the flight log. GJ switches it on by itself after every successful Connect (see
 * autoStartVideo), so streamon is done before the pilot can press takeoff; the button turns it off and on.
 */
export class ControllerVideo extends ControllerProbe {
  /** The flight log the recordings so far belong to, and how many Video presses it has had. */
  private videoLog: string | null = null;
  private videoPresses = 0;

  /** The MP4 for this Video press: the first in a flight log takes its plain name, later ones a number. */
  private nextMp4Path(): string | null {
    const log = this.recording ? (this.opts.recorder?.path ?? null) : null;
    if (log === null) return null;
    if (log !== this.videoLog) {
      this.videoLog = log;
      this.videoPresses = 0;
    }
    this.videoPresses++;
    return mp4PathFor(log, this.videoPresses);
  }

  /**
   * Called after a Connect that worked: start the video without blocking the connect result. A failed
   * streamon is retried once after 2 s, only if the same session is still connected and video is still off.
   * Does nothing when this build has no video pipeline.
   */
  protected autoStartVideo(): void {
    if (!this.opts.startVideo) return;
    const s = this.session;
    void this.autoStartOnce(s, true);
  }

  private async autoStartOnce(s: unknown, first: boolean): Promise<void> {
    if (this.closed || this.session !== s || this.video !== null) return;
    if (first) {
      this.addLog("Video on: automatic");
      this.opts.recorder?.record({ type: "ui", action: "video-on", source: "app" });
    }
    const r = await this.startVideo();
    if (r.ok || !first) return;
    setTimeout(() => void this.autoStartOnce(s, false), AUTO_VIDEO_RETRY_MS);
  }

  /** Switch the drone's video on and start relaying and recording it. Needs a connected session. */
  async startVideo(): Promise<ActionResult> {
    if (this.video !== null) return { ok: true };
    const start = this.opts.startVideo;
    if (!start) return { ok: false, message: "Video is not available in this build" };
    const s = this.session;
    const t = this.transport;
    if (!s || !t || this.noSendingSession()) return { ok: false, message: "Connect first" };
    this.addLog("Video on: asking the drone to stream");
    const r = await s.startVideo();
    if (!r.ok) {
      this.addLog(`Video did not start: ${r.reply ?? r.reason}`, "error");
      return { ok: false, message: r.reply ?? r.reason };
    }
    if (this.session !== s || this.video !== null) return { ok: false, message: "The session changed" };
    const relayPort = this.opts.relayPort ?? DEFAULT_RELAY_PORT;
    const mp4Path = this.nextMp4Path();
    this.video = start({
      transport: t,
      videoPort: this.opts.videoPort ?? TELLO_DEFAULTS.videoPort,
      relayPort,
      mp4Path,
      log: (e) => this.opts.recorder?.record(e),
    });
    this.videoRecording = mp4Path !== null;
    this.videoSinceMs = Date.now();
    this.addLog(`Video on: relaying to 127.0.0.1:${relayPort}${mp4Path ? `, recording ${mp4Path}` : ""}`);
    return { ok: true };
  }

  /** Stop relaying and finish the recording, then ask the drone to stop streaming. */
  async stopVideo(): Promise<ActionResult> {
    if (this.video === null) return { ok: true };
    await this.stopVideoPipeline();
    const s = this.session;
    if (s && !this.noSendingSession()) {
      const r = await s.stopVideo();
      if (!r.ok) this.addLog(`The drone did not confirm streamoff: ${r.reply ?? r.reason}`, "error");
    }
    return { ok: true };
  }
}
