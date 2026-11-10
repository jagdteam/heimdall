import dgram from "node:dgram";
import { readFileSync } from "node:fs";

export interface FakeTelloOptions {
  /** Default "127.0.0.1". */
  host?: string;
  /** Default 8889; 0 = any free port. */
  commandPort?: number;
  /** Client port state is sent to; default 8890. */
  stateTargetPort?: number;
  /** Default 100. */
  stateIntervalMs?: number;
  /** Default 1500. */
  takeoffDelayMs?: number;
  /** Default 1500. */
  landDelayMs?: number;
  /** Default 500. */
  moveDelayMs?: number;
  /**
   * Default true: behave like the real Tello during a takeoff. Every command except emergency
   * (and rc) gets no reply and a land is dropped; if any command arrived during the takeoff, its
   * "ok" is never sent either. false: a busy drone answers "error" instead.
   */
  realBusy?: boolean;
  /**
   * Default false, like the latest real observation: "emergency" stops the motors and the drone
   * sends NO reply. true: reply "ok" (seen on 2026-11-05).
   */
  emergencyReply?: boolean;
  /** Default true. false: land completes (motors stop) but the drone sends no "ok", as seen on the real drone. */
  landReply?: boolean;
  /** Raw H.264 Annex-B file replayed (looped) after "streamon". No video if unset. */
  videoFile?: string;
  /** Client port video datagrams go to; default 11111. */
  videoTargetPort?: number;
  /** Access units sent per second; default 30. */
  videoFps?: number;
}

export interface FakeTello {
  /** Actual bound command port. */
  readonly port: number;
  /** Every non-rc command text, in order. */
  readonly received: string[];
  readonly rcCount: number;
  readonly flying: boolean;
  /** false = stop sending state (simulates link loss). */
  setStateEnabled(on: boolean): void;
  /** Test hook: the drone hits something. Motors stop, tof reads 10, h goes nonsense, nothing pending is answered. */
  crash(): void;
  /** Motor-on seconds, as in the state `time` field. */
  readonly motorSeconds: number;
  close(): Promise<void>;
}

const MOVE = /^(up|down|left|right|forward|back|cw|ccw|flip)\s+\S+$/;

const VIDEO_DATAGRAM = 1460;

/**
 * Split an Annex-B stream into frame-sized segments (one tick each). A segment
 * starts at an AUD, at SPS/PPS/SEI after a slice, or at a slice whose
 * first_mb_in_slice is 0 (top bit of the byte after the NAL header) once the
 * current segment already holds a slice. Local scanner; no tello-core import.
 */
function splitFrames(data: Uint8Array): Uint8Array[] {
  const starts: number[] = [];
  for (let i = 0; i + 3 < data.length; i++) {
    if (data[i] === 0 && data[i + 1] === 0 && data[i + 2] === 1) starts.push(i);
  }
  const frames: Uint8Array[] = [];
  let segStart = starts[0] ?? 0;
  let hasSlice = false;
  for (const at of starts) {
    const t = (data[at + 3] ?? 0) & 0x1f;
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

export async function startFakeTello(opts: FakeTelloOptions = {}): Promise<FakeTello> {
  const host = opts.host ?? "127.0.0.1";
  const stateTargetPort = opts.stateTargetPort ?? 8890;
  const stateIntervalMs = opts.stateIntervalMs ?? 100;
  const takeoffDelayMs = opts.takeoffDelayMs ?? 1500;
  const landDelayMs = opts.landDelayMs ?? 1500;
  const moveDelayMs = opts.moveDelayMs ?? 500;
  const realBusy = opts.realBusy ?? true;
  const emergencyReply = opts.emergencyReply ?? false;
  const landReply = opts.landReply ?? true;
  const videoTargetPort = opts.videoTargetPort ?? 11111;
  const videoFps = opts.videoFps ?? 30;
  const videoFrames = opts.videoFile ? splitFrames(new Uint8Array(readFileSync(opts.videoFile))) : [];

  const sock = dgram.createSocket("udp4");
  await new Promise<void>((resolve, reject) => {
    sock.once("error", reject);
    sock.bind(opts.commandPort ?? 8889, host, () => {
      sock.removeListener("error", reject);
      resolve();
    });
  });
  sock.on("error", () => {});

  const received: string[] = [];
  let rcCount = 0;
  let sdk = false;
  let flying = false;
  let stateEnabled = true;
  let takeoffActive = false;
  /** A command arrived during the running takeoff, so its "ok" is dropped. */
  let takeoffSpoiled = false;
  let closed = false;
  /** Motors run from takeoff start until land, emergency or crash. `time` counts their seconds. */
  let motorsSince: number | null = null;
  let motorMs = 0;
  let crashed = false;
  let pending: ReturnType<typeof setTimeout> | undefined;
  let stateTimer: ReturnType<typeof setInterval> | undefined;
  let stateAddress = host;
  let videoTimer: ReturnType<typeof setInterval> | undefined;
  let videoIndex = 0;

  const startVideo = (address: string) => {
    if (videoTimer || videoFrames.length === 0) return;
    videoTimer = setInterval(() => {
      if (closed) return;
      const frame = videoFrames[videoIndex]!;
      videoIndex = (videoIndex + 1) % videoFrames.length;
      for (let off = 0; off < frame.length; off += VIDEO_DATAGRAM) {
        sock.send(frame.subarray(off, Math.min(off + VIDEO_DATAGRAM, frame.length)), videoTargetPort, address);
      }
    }, 1000 / videoFps);
  };

  const stopVideo = () => {
    if (videoTimer) clearInterval(videoTimer);
    videoTimer = undefined;
  };

  const motorsOn = () => {
    if (motorsSince === null) motorsSince = Date.now();
  };
  const motorsOff = () => {
    if (motorsSince !== null) motorMs += Date.now() - motorsSince;
    motorsSince = null;
  };
  const motorSeconds = () => Math.floor((motorMs + (motorsSince === null ? 0 : Date.now() - motorsSince)) / 1000);

  const reply = (text: string, port: number, address: string) => {
    if (closed) return;
    sock.send(text, port, address);
  };

  const stateText = () => {
    const h = flying ? 80 : crashed ? -90 : 0;
    const tof = flying ? 90 : 10;
    return `pitch:0;roll:0;yaw:0;vgx:0;vgy:0;vgz:0;templ:83;temph:85;tof:${tof};h:${h};bat:87;baro:-60.08;time:${motorSeconds()};agx:0.00;agy:0.00;agz:-1000.00;\r\n`;
  };

  const startState = (address: string) => {
    stateAddress = address;
    if (stateTimer) return;
    stateTimer = setInterval(() => {
      if (stateEnabled && !closed) sock.send(stateText(), stateTargetPort, stateAddress);
    }, stateIntervalMs);
  };

  /** Run a delayed action; the drone is busy until it fires. */
  const later = (ms: number, act: () => void) => {
    pending = setTimeout(() => {
      pending = undefined;
      act();
    }, ms);
  };

  sock.on("message", (msg, rinfo) => {
    const text = msg.toString("ascii").trim();
    const { port, address } = rinfo;
    if (text.startsWith("rc ")) {
      rcCount++;
      return;
    }
    received.push(text);
    if (realBusy && takeoffActive && text !== "emergency") {
      takeoffSpoiled = true;
      return;
    }
    const busy = pending !== undefined;
    if (text === "command") {
      if (busy) return reply("error", port, address);
      sdk = true;
      startState(address);
      return reply("ok", port, address);
    }
    if (!sdk) return reply("error", port, address);
    if (text === "emergency") {
      if (pending) clearTimeout(pending);
      pending = undefined;
      takeoffActive = false;
      flying = false;
      motorsOff();
      if (emergencyReply) reply("ok", port, address);
      return;
    }
    if (busy) return reply("error", port, address);
    if (text === "takeoff") {
      if (flying) return reply("error", port, address);
      takeoffActive = true;
      takeoffSpoiled = false;
      crashed = false;
      motorsOn();
      return later(takeoffDelayMs, () => {
        flying = true;
        takeoffActive = false;
        if (!takeoffSpoiled) reply("ok", port, address);
      });
    }
    if (text === "land") {
      if (!flying) return reply("error", port, address);
      return later(landDelayMs, () => {
        flying = false;
        motorsOff();
        if (landReply) reply("ok", port, address);
      });
    }
    if (text === "streamon") {
      startVideo(address);
      return reply("ok", port, address);
    }
    if (text === "streamoff") {
      stopVideo();
      return reply("ok", port, address);
    }
    if (/^speed\s+\S+$/.test(text)) {
      return reply("ok", port, address);
    }
    if (MOVE.test(text)) {
      if (!flying) return reply("error", port, address);
      return later(moveDelayMs, () => reply("ok", port, address));
    }
    if (text === "battery?") return reply("87", port, address);
    if (text.endsWith("?")) return reply("0", port, address);
    reply("error", port, address);
  });

  return {
    get port() {
      return sock.address().port;
    },
    received,
    get rcCount() {
      return rcCount;
    },
    get flying() {
      return flying;
    },
    get motorSeconds() {
      return motorSeconds();
    },
    crash() {
      if (pending) clearTimeout(pending);
      pending = undefined;
      takeoffActive = false;
      flying = false;
      crashed = true;
      motorsOff();
    },
    setStateEnabled(on: boolean) {
      stateEnabled = on;
    },
    close() {
      if (closed) return Promise.resolve();
      closed = true;
      if (pending) clearTimeout(pending);
      if (stateTimer) clearInterval(stateTimer);
      stopVideo();
      return new Promise<void>((r) => sock.close(() => r()));
    },
  };
}
