import dgram from "node:dgram";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { buildPacket, parsePacket } from "./packet";
import { neutralStickPayload } from "./stick";
import { decodeFlightStatus, type FlightStatus } from "./flight-status";
import { decodeImu, decodeLogData, decodeMvo, LOG_IMU_ID, LOG_MVO_ID, type Imu, type Mvo } from "./log";

/**
 * SAFETY: the only packet ids this probe may ever send after connecting.
 * 0x50 = neutral stick heartbeat, 0x1050 = log header ack. Nothing else, ever.
 */
export const ALLOWED_SEND_IDS: ReadonlySet<number> = new Set([0x50, 0x1050]);

const STICK_TYPE = 0x60;

export interface ProbeOptions {
  droneIp?: string;
  dronePort?: number;
  localPort?: number;
  videoPort?: number;
  sticks?: boolean;
  logFile?: string;
  /** type byte for the log header ack; spec: 0x50 (TelloPy) or 0x70 (TelloLib), unconfirmed */
  logAckType?: number;
  /** wait for log data after acking before retrying once with the other type byte */
  ackRetryMs?: number;
  connectRetryMs?: number;
  stickIntervalMs?: number;
  viewIntervalMs?: number;
  onView?: (lines: string[]) => void;
  print?: (line: string) => void;
}

type Range = { min: number; max: number };
const emptyRange = (): Range => ({ min: Infinity, max: -Infinity });

export interface ProbeState {
  connected: boolean;
  flight?: FlightStatus;
  light?: { value: number; raw_hex: string };
  wifi?: number;
  mvo?: Mvo;
  imu?: Imu;
  counts: Record<string, number>;
  recordCounts: Record<string, number>;
  unknownIds: number[];
  badPackets: number;
  mvoRange: { pos_a: Range; pos_b: Range; pos_c: Range };
  logAck: { sent: number[]; workedType?: number };
}

export interface ProbeSummary {
  counts: Record<string, number>;
  recordCounts: Record<string, number>;
  unknownIds: string[];
  badPackets: number;
  mvoRange: ProbeState["mvoRange"];
  logFile: string;
}

export interface Probe {
  state: ProbeState;
  localPort: number;
  logFile: string;
  stop(): Promise<ProbeSummary>;
}

function defaultLogFile(): string {
  const d = new Date();
  const p = (n: number) => String(n).padStart(2, "0");
  const stamp = `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
  const here = path.dirname(fileURLToPath(import.meta.url));
  return path.join(here, "..", "logs", `probe-${stamp}.jsonl`);
}

const hex = (b: Uint8Array) => Buffer.from(b).toString("hex");
const h = (n: number) => "0x" + n.toString(16).padStart(2, "0");
const f = (n: number | undefined, d = 3) => (n === undefined ? "-" : n.toFixed(d));

export function renderView(s: ProbeState): string[] {
  const fl = s.flight;
  const lines: string[] = [];
  lines.push(`connected: ${s.connected ? "yes" : "no"}   log ack: ${s.logAck.workedType === undefined ? (s.logAck.sent.length ? "sent " + s.logAck.sent.map(h).join(",") + ", waiting" : "-") : "worked with type " + h(s.logAck.workedType)}`);
  lines.push(`height: ${fl ? fl.height_dm + " dm" : "-"}   battery: ${fl ? fl.battery_pct + " %" : "-"}   down_visual: ${fl ? fl.flags.down_visual : "-"}   light: ${s.light ? s.light.value : "-"}   wifi: ${s.wifi ?? "-"}`);
  const m = s.mvo;
  lines.push(m ? `MVO count ${m.count}  vel raw (${m.vx}, ${m.vy}, ${m.vz})` : "MVO: no data yet");
  lines.push(m ? `    pos_a ${f(m.pos_a)}  pos_b ${f(m.pos_b)}  pos_c ${f(m.pos_c)}  uncertainty ${f(m.uncertainty, 4)}` : "");
  const i = s.imu;
  lines.push(i ? `IMU quat w,x,y,z (${i.quat.map((v) => f(v)).join(", ")})  temp ${f(i.temperature, 2)}` : "IMU: no data yet");
  lines.push("packets by id: " + (Object.entries(s.counts).map(([k, v]) => `${k}=${v}`).join(" ") || "-"));
  lines.push("unknown ids: " + (s.unknownIds.map(h).join(" ") || "-"));
  return lines.filter((l) => l !== "");
}

export async function startProbe(opts: ProbeOptions = {}): Promise<Probe> {
  const droneIp = opts.droneIp ?? "192.168.10.1";
  const dronePort = opts.dronePort ?? 8889;
  const videoPort = opts.videoPort ?? 6038;
  const sticks = opts.sticks ?? true;
  const logFile = opts.logFile ?? defaultLogFile();
  const ackRetryMs = opts.ackRetryMs ?? 3000;
  const print = opts.print ?? ((l: string) => console.log(l));
  const firstAckType = opts.logAckType ?? 0x50;

  fs.mkdirSync(path.dirname(logFile), { recursive: true });

  const state: ProbeState = {
    connected: false,
    counts: {},
    recordCounts: {},
    unknownIds: [],
    badPackets: 0,
    mvoRange: { pos_a: emptyRange(), pos_b: emptyRange(), pos_c: emptyRange() },
    logAck: { sent: [] },
  };

  const sock = dgram.createSocket("udp4");
  const timers: NodeJS.Timeout[] = [];
  let seq = 0;
  let stopped = false;
  let headerId: [number, number] | undefined;
  let gotLogData = false;

  const event = (kind: string, data: Record<string, unknown> = {}) => {
    if (stopped) return;
    fs.appendFileSync(logFile, JSON.stringify({ t: new Date().toISOString(), kind, ...data }) + "\n");
  };

  /** the single exit for everything sent after connect; refuses anything off the allow-list */
  const sendPacket = (type: number, id: number, payload: Uint8Array) => {
    if (!ALLOWED_SEND_IDS.has(id)) throw new Error(`refusing to send disallowed id ${h(id)}`);
    seq = (seq + 1) & 0xffff;
    sock.send(buildPacket({ type, id, seq, payload }), dronePort, droneIp);
  };

  const sendConnReq = () => {
    const b = Buffer.alloc(11);
    b.write("conn_req:", 0, "latin1");
    b.writeUInt16LE(videoPort, 9);
    sock.send(b, dronePort, droneIp);
  };

  const sendAck = (type: number) => {
    if (!headerId) return;
    sendPacket(type, 0x1050, Uint8Array.of(0, headerId[0], headerId[1]));
    state.logAck.sent.push(type);
    event("log_ack_sent", { type });
    print(`log header acked with type byte ${h(type)}`);
  };

  const bump = (rec: Record<string, number>, key: string) => {
    rec[key] = (rec[key] ?? 0) + 1;
  };

  const onLogData = (payload: Uint8Array) => {
    if (!gotLogData) {
      gotLogData = true;
      state.logAck.workedType = state.logAck.sent[state.logAck.sent.length - 1];
      event("log_ack_worked", { type: state.logAck.workedType });
      print(`log data is flowing; ack type byte that worked: ${state.logAck.workedType === undefined ? "?" : h(state.logAck.workedType)}`);
    }
    for (const r of decodeLogData(payload)) {
      if (r.id === LOG_MVO_ID) {
        bump(state.recordCounts, "mvo");
        const m = decodeMvo(r.payload);
        if (!m) continue;
        state.mvo = m;
        for (const k of ["pos_a", "pos_b", "pos_c"] as const) {
          const v = m[k];
          if (Number.isFinite(v)) {
            state.mvoRange[k].min = Math.min(state.mvoRange[k].min, v);
            state.mvoRange[k].max = Math.max(state.mvoRange[k].max, v);
          }
        }
        event("mvo", { tick: r.tick, ...m, raw_hex: hex(r.payload) });
      } else if (r.id === LOG_IMU_ID) {
        bump(state.recordCounts, "imu");
        const i = decodeImu(r.payload);
        if (!i) continue;
        state.imu = i;
        event("imu", { tick: r.tick, ...i, raw_hex: hex(r.payload) });
      } else {
        bump(state.recordCounts, h(r.id));
      }
    }
  };

  sock.on("message", (msg) => {
    if (stopped) return;
    if (msg.subarray(0, 9).toString("latin1") === "conn_ack:") {
      if (!state.connected) {
        state.connected = true;
        print("connected");
        event("connected", { raw_hex: hex(msg) });
        if (sticks) {
          timers.push(
            setInterval(() => sendPacket(STICK_TYPE, 0x50, neutralStickPayload(new Date())), opts.stickIntervalMs ?? 50),
          );
        }
      }
      return;
    }
    const p = parsePacket(msg);
    if (!p.ok) {
      state.badPackets++;
      event("bad_packet", { reason: p.reason, raw_hex: hex(msg.subarray(0, 64)) });
      return;
    }
    bump(state.counts, h(p.id));
    switch (p.id) {
      case 0x56: {
        const s = decodeFlightStatus(p.payload);
        if (s) {
          state.flight = s;
          event("flight_status", { ...s });
        }
        break;
      }
      case 0x35:
        // payload layout is not in the spec: value = first byte (interpretation), raw kept alongside
        state.light = { value: p.payload[0] ?? 0, raw_hex: hex(p.payload) };
        event("light", { ...state.light });
        break;
      case 0x1a:
        state.wifi = p.payload[0];
        event("wifi", { value: p.payload[0], raw_hex: hex(p.payload) });
        break;
      case 0x1050:
        if (p.payload.length >= 2) {
          headerId = [p.payload[0]!, p.payload[1]!];
          event("log_header", { raw_hex: hex(p.payload) });
          sendAck(firstAckType);
          timers.push(
            setTimeout(() => {
              if (!gotLogData && state.logAck.sent.length === 1) {
                const other = firstAckType === 0x50 ? 0x70 : 0x50;
                print(`no log data within ${ackRetryMs} ms; retrying ack with type byte ${h(other)}`);
                sendAck(other);
              }
            }, ackRetryMs),
          );
        }
        break;
      case 0x1051:
        onLogData(p.payload);
        break;
      default:
        if (!state.unknownIds.includes(p.id)) state.unknownIds.push(p.id);
        event("unknown", { id: p.id, type: p.type, payload_hex: hex(p.payload.subarray(0, 64)) });
    }
  });

  await new Promise<void>((resolve, reject) => {
    sock.once("error", reject);
    sock.bind(opts.localPort ?? 8800, () => resolve());
  });
  const localPort = sock.address().port;

  sendConnReq();
  timers.push(
    setInterval(() => {
      if (!state.connected) sendConnReq();
    }, opts.connectRetryMs ?? 2000),
  );
  if (opts.onView) {
    const onView = opts.onView;
    timers.push(setInterval(() => onView(renderView(state)), opts.viewIntervalMs ?? 200));
  }

  let summary: ProbeSummary | undefined;
  const stop = async (): Promise<ProbeSummary> => {
    if (summary) return summary;
    stopped = true;
    for (const t of timers) {
      clearInterval(t);
      clearTimeout(t);
    }
    timers.length = 0;
    await new Promise<void>((r) => sock.close(() => r()));
    summary = {
      counts: state.counts,
      recordCounts: state.recordCounts,
      unknownIds: state.unknownIds.map(h),
      badPackets: state.badPackets,
      mvoRange: state.mvoRange,
      logFile,
    };
    return summary;
  };

  return { state, localPort, logFile, stop };
}
