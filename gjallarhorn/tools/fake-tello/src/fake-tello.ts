import dgram from "node:dgram";
import { readFileSync } from "node:fs";
import type { FakeTello, FakeTelloOptions } from "./fake-tello-types";
import { VideoStreamer, splitFrames } from "./fake-tello-video";

export type { FakeTello, FakeTelloOptions } from "./fake-tello-types";

/** The text commands that move the drone and need it to be flying. */
const MOVE = /^(up|down|left|right|forward|back|cw|ccw|flip)\s+\S+$/;

/** The options with every default filled in. */
interface Config {
  host: string;
  stateSendPort: number;
  stateIntervalMs: number;
  takeoffDelayMs: number;
  landDelayMs: number;
  moveDelayMs: number;
  realBusy: boolean;
  emergencyReply: boolean;
  landReply: boolean;
}

/** Fill in the default for every option the caller left out. */
function resolveConfig(opts: FakeTelloOptions): Config {
  return {
    host: opts.host ?? "127.0.0.1",
    stateSendPort: opts.stateSendPort ?? 8890,
    stateIntervalMs: opts.stateIntervalMs ?? 100,
    takeoffDelayMs: opts.takeoffDelayMs ?? 1500,
    landDelayMs: opts.landDelayMs ?? 1500,
    moveDelayMs: opts.moveDelayMs ?? 500,
    realBusy: opts.realBusy ?? true,
    emergencyReply: opts.emergencyReply ?? false,
    landReply: opts.landReply ?? true,
  };
}

/** Counts how long the motors have run (the state `time` field), in whole seconds. */
class MotorClock {
  /** Motors run from takeoff start until land, emergency or crash. */
  private since: number | null = null;
  private doneMs = 0;

  /** The motors start running (no effect if they already are). */
  on(): void {
    if (this.since === null) this.since = Date.now();
  }

  /** The motors stop; the time they ran is added to the total. */
  off(): void {
    if (this.since !== null) this.doneMs += Date.now() - this.since;
    this.since = null;
  }

  /** Whole seconds the motors have run so far. */
  seconds(): number {
    return Math.floor((this.doneMs + (this.since === null ? 0 : Date.now() - this.since)) / 1000);
  }
}

/** The fake drone itself: answers commands like a Tello (including its quirks) and sends state packets. */
class FakeDrone implements FakeTello {
  readonly received: string[] = [];
  rcCount = 0;
  flying = false;
  private sdk = false;
  private stateEnabled = true;
  private takeoffActive = false;
  /** A command arrived during the running takeoff, so its "ok" is dropped. */
  private takeoffSpoiled = false;
  private closed = false;
  private crashed = false;
  private readonly motors = new MotorClock();
  private pending: ReturnType<typeof setTimeout> | undefined;
  private stateTimer: ReturnType<typeof setInterval> | undefined;
  private stateAddress: string;
  private readonly video: VideoStreamer;

  /** The socket is already bound; the drone wires itself to it. */
  constructor(
    private readonly sock: dgram.Socket,
    private readonly cfg: Config,
    videoFrames: Uint8Array[],
    videoSendPort: number,
    videoFps: number,
  ) {
    this.stateAddress = cfg.host;
    this.video = new VideoStreamer(sock, videoFrames, videoSendPort, videoFps, () => this.closed);
    sock.on("message", (msg, rinfo) => this.onMessage(msg, rinfo));
  }

  /** The command port the socket is actually bound to. */
  get port(): number {
    return this.sock.address().port;
  }

  /** Motor-on seconds, as in the state `time` field. */
  get motorSeconds(): number {
    return this.motors.seconds();
  }

  /** Send a text reply, unless the drone is closed. */
  private reply(text: string, port: number, address: string): void {
    if (this.closed) return;
    this.sock.send(text, port, address);
  }

  /** One state packet in the real drone's key:value format; height and tof follow flying and crashed. */
  private stateText(): string {
    const h = this.flying ? 80 : this.crashed ? -90 : 0;
    const tof = this.flying ? 90 : 10;
    return `pitch:0;roll:0;yaw:0;vgx:0;vgy:0;vgz:0;templ:83;temph:85;tof:${tof};h:${h};bat:87;baro:-60.08;time:${this.motors.seconds()};agx:0.00;agy:0.00;agz:-1000.00;\r\n`;
  }

  /** Start sending state packets to the client that sent "command" (once; later calls only update the address). */
  private startState(address: string): void {
    this.stateAddress = address;
    if (this.stateTimer) return;
    this.stateTimer = setInterval(() => {
      if (this.stateEnabled && !this.closed) this.sock.send(this.stateText(), this.cfg.stateSendPort, this.stateAddress);
    }, this.cfg.stateIntervalMs);
  }

  /** Run a delayed action; the drone is busy until it runs. */
  private later(ms: number, act: () => void): void {
    this.pending = setTimeout(() => {
      this.pending = undefined;
      act();
    }, ms);
  }

  /** Cancel the delayed action, if any: the drone is no longer busy. */
  private cancelPending(): void {
    if (this.pending) clearTimeout(this.pending);
    this.pending = undefined;
  }

  /** Handle one datagram: count rc, record the command, apply the takeoff-busy rule, then route it. */
  private onMessage(msg: Buffer, rinfo: dgram.RemoteInfo): void {
    const text = msg.toString("ascii").trim();
    const { port, address } = rinfo;
    if (text.startsWith("rc ")) {
      this.rcCount++;
      return;
    }
    this.received.push(text);
    if (this.cfg.realBusy && this.takeoffActive && text !== "emergency") {
      this.takeoffSpoiled = true; // the real drone ignores it and also withholds the takeoff ok
      return;
    }
    const busy = this.pending !== undefined;
    /** Reply to the sender of this datagram. */
    const answer = (t: string) => this.reply(t, port, address);
    if (text === "command") {
      if (busy) return answer("error");
      this.sdk = true;
      this.startState(address);
      return answer("ok");
    }
    if (!this.sdk) return answer("error");
    if (text === "emergency") return this.onEmergency(answer);
    if (busy) return answer("error");
    if (text === "takeoff") return this.onTakeoff(answer);
    if (text === "land") return this.onLand(answer);
    this.onOther(text, answer, address);
  }

  /** Emergency: stop everything at once; the reply is optional (see the emergencyReply option). */
  private onEmergency(answer: (t: string) => void): void {
    this.cancelPending();
    this.takeoffActive = false;
    this.flying = false;
    this.motors.off();
    if (this.cfg.emergencyReply) answer("ok");
  }

  /** Takeoff: busy for takeoffDelayMs, then flying; the ok is dropped if a command arrived meanwhile. */
  private onTakeoff(answer: (t: string) => void): void {
    if (this.flying) return answer("error");
    this.takeoffActive = true;
    this.takeoffSpoiled = false;
    this.crashed = false;
    this.motors.on();
    this.later(this.cfg.takeoffDelayMs, () => {
      this.flying = true;
      this.takeoffActive = false;
      if (!this.takeoffSpoiled) answer("ok");
    });
  }

  /** Land: busy for landDelayMs, then on the ground with motors off; the ok is optional (landReply). */
  private onLand(answer: (t: string) => void): void {
    if (!this.flying) return answer("error");
    this.later(this.cfg.landDelayMs, () => {
      this.flying = false;
      this.motors.off();
      if (this.cfg.landReply) answer("ok");
    });
  }

  /** Video on and off, speed, moves, and queries; anything unknown gets "error". */
  private onOther(text: string, answer: (t: string) => void, address: string): void {
    if (text === "streamon") {
      this.video.start(address);
      return answer("ok");
    }
    if (text === "streamoff") {
      this.video.stop();
      return answer("ok");
    }
    if (/^speed\s+\S+$/.test(text)) return answer("ok");
    if (MOVE.test(text)) {
      if (!this.flying) return answer("error");
      return this.later(this.cfg.moveDelayMs, () => answer("ok"));
    }
    if (text === "battery?") return answer("87");
    if (text.endsWith("?")) return answer("0");
    answer("error");
  }

  /** Test hook: the drone hits something. Motors stop, tof reads 10, h goes nonsense, nothing pending is answered. */
  crash(): void {
    this.cancelPending();
    this.takeoffActive = false;
    this.flying = false;
    this.crashed = true;
    this.motors.off();
  }

  /** false = stop sending state (simulates link loss). */
  setStateEnabled(on: boolean): void {
    this.stateEnabled = on;
  }

  /** Stop all timers and close the socket; safe to call twice. */
  close(): Promise<void> {
    if (this.closed) return Promise.resolve();
    this.closed = true;
    this.cancelPending();
    if (this.stateTimer) clearInterval(this.stateTimer);
    this.video.stop();
    return new Promise<void>((r) => this.sock.close(() => r()));
  }
}

/** Bind a UDP socket to the command port and resolve once it is listening. */
async function bindSocket(port: number, host: string): Promise<dgram.Socket> {
  const sock = dgram.createSocket("udp4");
  await new Promise<void>((resolve, reject) => {
    sock.once("error", reject);
    sock.bind(port, host, () => {
      sock.removeListener("error", reject);
      resolve();
    });
  });
  sock.on("error", () => {}); // later socket errors are ignored: this is a test double
  return sock;
}

/** Start a fake Tello on UDP; see FakeTelloOptions for the knobs. */
export async function startFakeTello(opts: FakeTelloOptions = {}): Promise<FakeTello> {
  const cfg = resolveConfig(opts);
  const videoFrames = opts.videoFile ? splitFrames(new Uint8Array(readFileSync(opts.videoFile))) : [];
  const sock = await bindSocket(opts.commandPort ?? 8889, cfg.host);
  return new FakeDrone(sock, cfg, videoFrames, opts.videoSendPort ?? 11111, opts.videoFps ?? 30);
}
