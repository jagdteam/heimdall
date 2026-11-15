import dgram from "node:dgram";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { buildPacket, parsePacket } from "./packet";
import { neutralStickPayload } from "./stick";
import { decodeFlightStatus } from "./flight-status";
import { decodeImu, decodeLogData, decodeMvo, LOG_IMU_ID, LOG_MVO_ID } from "./log";
import { emptyRange, type Probe, type ProbeOptions, type ProbeState, type ProbeSummary } from "./probe-types";
import { h, hex, renderView } from "./probe-view";

export type { Probe, ProbeOptions, ProbeState, ProbeSummary } from "./probe-types";
export { renderView } from "./probe-view";

/**
 * SAFETY: the only packet ids this probe may ever send after connecting.
 * 0x50 = neutral stick heartbeat, 0x1050 = log header ack. Nothing else, ever.
 */
export const ALLOWED_SEND_IDS: ReadonlySet<number> = new Set([0x50, 0x1050]);

/** Packet type byte of the neutral stick heartbeat. */
const STICK_TYPE = 0x60;

/** A log file name under ../logs that carries the current local date and time. */
function defaultLogFile(): string {
  const d = new Date();
  /** Two-digit zero padding for the date parts. */
  const p = (n: number) => String(n).padStart(2, "0");
  const stamp = `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
  const here = path.dirname(fileURLToPath(import.meta.url));
  return path.join(here, "..", "logs", `probe-${stamp}.jsonl`);
}

/** Add one to the counter for key. */
const bump = (rec: Record<string, number>, key: string) => {
  rec[key] = (rec[key] ?? 0) + 1;
};

/** One probe run: owns the UDP socket, the state it learns, the JSONL log and the timers. */
class ProbeRun {
  readonly state: ProbeState = {
    connected: false,
    counts: {},
    recordCounts: {},
    unknownIds: [],
    badPackets: 0,
    mvoRange: { pos_a: emptyRange(), pos_b: emptyRange(), pos_c: emptyRange() },
    logAck: { sent: [] },
  };
  readonly logFile: string;
  localPort = 0;
  private readonly droneIp: string;
  private readonly dronePort: number;
  private readonly videoPort: number;
  private readonly ackRetryMs: number;
  private readonly firstAckType: number;
  private readonly print: (line: string) => void;
  private readonly sock = dgram.createSocket("udp4");
  private readonly timers: NodeJS.Timeout[] = [];
  private seq = 0;
  private stopped = false;
  private headerId: [number, number] | undefined;
  private gotLogData = false;
  private summary: ProbeSummary | undefined;

  /** Fill in defaults and make sure the log folder exists. */
  constructor(private readonly opts: ProbeOptions) {
    this.droneIp = opts.droneIp ?? "192.168.10.1";
    this.dronePort = opts.dronePort ?? 8889;
    this.videoPort = opts.videoPort ?? 6038;
    this.logFile = opts.logFile ?? defaultLogFile();
    this.ackRetryMs = opts.ackRetryMs ?? 3000;
    this.print = opts.print ?? ((l: string) => console.log(l));
    this.firstAckType = opts.logAckType ?? 0x50;
    fs.mkdirSync(path.dirname(this.logFile), { recursive: true });
    this.sock.on("message", (msg) => this.onMessage(msg));
  }

  /** Bind the socket, send the first connection request and start the retry and view timers. */
  async start(): Promise<void> {
    await new Promise<void>((resolve, reject) => {
      this.sock.once("error", reject);
      this.sock.bind(this.opts.localPort ?? 8800, () => resolve());
    });
    this.localPort = this.sock.address().port;
    this.sendConnReq();
    this.timers.push(
      setInterval(() => {
        if (!this.state.connected) this.sendConnReq();
      }, this.opts.connectRetryMs ?? 2000),
    );
    if (this.opts.onView) {
      const onView = this.opts.onView;
      this.timers.push(setInterval(() => onView(renderView(this.state)), this.opts.viewIntervalMs ?? 200));
    }
  }

  /** Append one event line to the JSONL log (nothing after stop). */
  private event(kind: string, data: Record<string, unknown> = {}): void {
    if (this.stopped) return;
    fs.appendFileSync(this.logFile, JSON.stringify({ t: new Date().toISOString(), kind, ...data }) + "\n");
  }

  /** The single exit for everything sent after connect; refuses anything off the allow-list. */
  private sendPacket(type: number, id: number, payload: Uint8Array): void {
    if (!ALLOWED_SEND_IDS.has(id)) throw new Error(`refusing to send disallowed id ${h(id)}`);
    this.seq = (this.seq + 1) & 0xffff;
    this.sock.send(buildPacket({ type, id, seq: this.seq, payload }), this.dronePort, this.droneIp);
  }

  /** The text handshake that starts the binary session: "conn_req:" plus our video port. */
  private sendConnReq(): void {
    const b = Buffer.alloc(11);
    b.write("conn_req:", 0, "latin1");
    b.writeUInt16LE(this.videoPort, 9);
    this.sock.send(b, this.dronePort, this.droneIp);
  }

  /** Acknowledge the log header with the given type byte (the spec is unsure which byte is right). */
  private sendAck(type: number): void {
    if (!this.headerId) return;
    this.sendPacket(type, 0x1050, Uint8Array.of(0, this.headerId[0], this.headerId[1]));
    this.state.logAck.sent.push(type);
    this.event("log_ack_sent", { type });
    this.print(`log header acked with type byte ${h(type)}`);
  }

  /** The first log data tells us which ack type byte worked; then every record in it is handled. */
  private onLogData(payload: Uint8Array): void {
    if (!this.gotLogData) {
      this.gotLogData = true;
      const sent = this.state.logAck.sent;
      this.state.logAck.workedType = sent[sent.length - 1];
      this.event("log_ack_worked", { type: this.state.logAck.workedType });
      const worked = this.state.logAck.workedType;
      this.print(`log data is flowing; ack type byte that worked: ${worked === undefined ? "?" : h(worked)}`);
    }
    for (const r of decodeLogData(payload)) {
      if (r.id === LOG_MVO_ID) this.onMvo(r.tick, r.payload);
      else if (r.id === LOG_IMU_ID) this.onImu(r.tick, r.payload);
      else bump(this.state.recordCounts, h(r.id));
    }
  }

  /** Decode an MVO record, keep it, widen the position ranges and log it. */
  private onMvo(tick: number, payload: Uint8Array): void {
    bump(this.state.recordCounts, "mvo");
    const m = decodeMvo(payload);
    if (!m) return;
    this.state.mvo = m;
    for (const k of ["pos_a", "pos_b", "pos_c"] as const) {
      const v = m[k];
      if (Number.isFinite(v)) {
        this.state.mvoRange[k].min = Math.min(this.state.mvoRange[k].min, v);
        this.state.mvoRange[k].max = Math.max(this.state.mvoRange[k].max, v);
      }
    }
    this.event("mvo", { tick, ...m, raw_hex: hex(payload) });
  }

  /** Decode an IMU record, keep it and log it. */
  private onImu(tick: number, payload: Uint8Array): void {
    bump(this.state.recordCounts, "imu");
    const i = decodeImu(payload);
    if (!i) return;
    this.state.imu = i;
    this.event("imu", { tick, ...i, raw_hex: hex(payload) });
  }

  /** Handle one datagram: the connection ack first, otherwise a parsed packet. */
  private onMessage(msg: Buffer): void {
    if (this.stopped) return;
    if (msg.subarray(0, 9).toString("latin1") === "conn_ack:") {
      this.onConnAck(msg);
      return;
    }
    const p = parsePacket(msg);
    if (!p.ok) {
      this.state.badPackets++;
      this.event("bad_packet", { reason: p.reason, raw_hex: hex(msg.subarray(0, 64)) });
      return;
    }
    bump(this.state.counts, h(p.id));
    this.onPacket(p);
  }

  /** The first connection ack marks us connected and starts the neutral stick heartbeat (unless sticks are off). */
  private onConnAck(msg: Buffer): void {
    if (this.state.connected) return;
    this.state.connected = true;
    this.print("connected");
    this.event("connected", { raw_hex: hex(msg) });
    if (this.opts.sticks ?? true) {
      this.timers.push(
        setInterval(
          () => this.sendPacket(STICK_TYPE, 0x50, neutralStickPayload(new Date())),
          this.opts.stickIntervalMs ?? 50,
        ),
      );
    }
  }

  /** Route a parsed packet by its id: flight status, light, wifi, log header, log data, or unknown. */
  private onPacket(p: { id: number; type: number; payload: Uint8Array }): void {
    switch (p.id) {
      case 0x56: {
        const s = decodeFlightStatus(p.payload);
        if (s) {
          this.state.flight = s;
          this.event("flight_status", { ...s });
        }
        break;
      }
      case 0x35:
        // payload layout is not in the spec: value = first byte (interpretation), raw kept alongside
        this.state.light = { value: p.payload[0] ?? 0, raw_hex: hex(p.payload) };
        this.event("light", { ...this.state.light });
        break;
      case 0x1a:
        this.state.wifi = p.payload[0];
        this.event("wifi", { value: p.payload[0], raw_hex: hex(p.payload) });
        break;
      case 0x1050:
        this.onLogHeader(p.payload);
        break;
      case 0x1051:
        this.onLogData(p.payload);
        break;
      default:
        if (!this.state.unknownIds.includes(p.id)) this.state.unknownIds.push(p.id);
        this.event("unknown", { id: p.id, type: p.type, payload_hex: hex(p.payload.subarray(0, 64)) });
    }
  }

  /** Remember the log header id, ack it, and retry once with the other type byte if no log data follows. */
  private onLogHeader(payload: Uint8Array): void {
    if (payload.length < 2) return;
    this.headerId = [payload[0]!, payload[1]!];
    this.event("log_header", { raw_hex: hex(payload) });
    this.sendAck(this.firstAckType);
    this.timers.push(
      setTimeout(() => {
        if (!this.gotLogData && this.state.logAck.sent.length === 1) {
          const other = this.firstAckType === 0x50 ? 0x70 : 0x50;
          this.print(`no log data within ${this.ackRetryMs} ms; retrying ack with type byte ${h(other)}`);
          this.sendAck(other);
        }
      }, this.ackRetryMs),
    );
  }

  /** Stop the timers, close the socket and return the totals; calling it again returns the same summary. */
  async stop(): Promise<ProbeSummary> {
    if (this.summary) return this.summary;
    this.stopped = true;
    for (const t of this.timers) {
      clearInterval(t);
      clearTimeout(t);
    }
    this.timers.length = 0;
    await new Promise<void>((r) => this.sock.close(() => r()));
    this.summary = {
      counts: this.state.counts,
      recordCounts: this.state.recordCounts,
      unknownIds: this.state.unknownIds.map(h),
      badPackets: this.state.badPackets,
      mvoRange: this.state.mvoRange,
      logFile: this.logFile,
    };
    return this.summary;
  }
}

/** Start a probe run: bind, send the connection request, and return a handle with the live state. */
export async function startProbe(opts: ProbeOptions = {}): Promise<Probe> {
  const run = new ProbeRun(opts);
  await run.start();
  return { state: run.state, localPort: run.localPort, logFile: run.logFile, stop: () => run.stop() };
}
