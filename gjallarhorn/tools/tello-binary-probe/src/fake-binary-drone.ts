import dgram from "node:dgram";
import { buildPacket, parsePacket } from "./packet";
import { encodeLogData, LOG_IMU_ID, LOG_MVO_ID } from "./log";

// Test helper: a pretend Tello speaking just enough of the binary protocol for the probe.
// Packets from the drone use type byte 0x00: the spec gives no drone-to-client type, and the probe
// must not depend on it.
const FAKE_DRONE_TYPE = 0x00;
export const FAKE_LOG_HEADER_ID = 0x1234;

export interface FakeBinaryDroneOptions {
  host?: string;
  port?: number; // 0 = free port
  /** the type byte that counts as a correct log-header ack (default 0x50) */
  expectedAckType?: number;
  statusIntervalMs?: number;
  logIntervalMs?: number;
}

export interface FakeBinaryDrone {
  port: number;
  /** every datagram received, in order */
  received: Buffer[];
  acked: boolean;
  stop(): Promise<void>;
}

export async function startFakeBinaryDrone(opts: FakeBinaryDroneOptions = {}): Promise<FakeBinaryDrone> {
  const host = opts.host ?? "127.0.0.1";
  const expectedAckType = opts.expectedAckType ?? 0x50;
  const sock = dgram.createSocket("udp4");
  const received: Buffer[] = [];
  const timers: NodeJS.Timeout[] = [];
  let client: { address: string; port: number } | undefined;
  let seq = 0;
  let tick = 1000;
  let moves = 0;
  const drone: FakeBinaryDrone = { port: 0, received, acked: false, stop };

  const send = (id: number, payload: Uint8Array) => {
    if (!client) return;
    sock.send(buildPacket({ type: FAKE_DRONE_TYPE, id, seq: seq++ & 0xffff, payload }), client.port, client.address);
  };

  function flightStatus(): Uint8Array {
    const p = new Uint8Array(24);
    const dv = new DataView(p.buffer);
    dv.setInt16(0, 5, true); // 0.5 m in dm
    p[10] = 0b00000101; // imu + down_visual
    p[12] = 80;
    return p;
  }

  function logData(): Uint8Array {
    moves++;
    const mvo = new Uint8Array(84);
    const dv = new DataView(mvo.buffer);
    dv.setUint16(0, 100 + moves, true);
    dv.setInt16(2, 12, true);
    dv.setFloat32(8, moves * 0.1, true); // position moves
    dv.setFloat32(12, moves * 0.05, true);
    dv.setFloat32(16, -0.5, true);
    dv.setFloat32(20, 0.02, true);
    const imu = new Uint8Array(108);
    const idv = new DataView(imu.buffer);
    idv.setFloat32(48, 1, true);
    idv.setInt16(106, 3100, true);
    tick += 10;
    return encodeLogData([
      { id: LOG_MVO_ID, tick, payload: mvo },
      { id: LOG_IMU_ID, tick: tick + 1, payload: imu },
    ]);
  }

  sock.on("message", (msg, rinfo) => {
    received.push(Buffer.from(msg));
    if (msg.subarray(0, 9).toString("latin1") === "conn_req:") {
      const first = !client;
      client = { address: rinfo.address, port: rinfo.port };
      sock.send(Buffer.concat([Buffer.from("conn_ack:"), msg.subarray(9, 11)]), rinfo.port, rinfo.address);
      if (first) {
        timers.push(setInterval(() => send(0x56, flightStatus()), opts.statusIntervalMs ?? 100));
        timers.push(
          setTimeout(() => send(0x1050, Uint8Array.of(FAKE_LOG_HEADER_ID & 0xff, FAKE_LOG_HEADER_ID >> 8, 0, 0)), 50),
        );
      }
      return;
    }
    const p = parsePacket(msg);
    if (p.ok && p.id === 0x1050 && p.type === expectedAckType && !drone.acked) {
      const want = [0, FAKE_LOG_HEADER_ID & 0xff, FAKE_LOG_HEADER_ID >> 8];
      if (want.every((b, i) => p.payload[i] === b)) {
        drone.acked = true;
        timers.push(
          setInterval(() => {
            send(0x1051, logData());
            send(0x35, Uint8Array.of(3));
          }, opts.logIntervalMs ?? 100),
        );
      }
    }
  });

  await new Promise<void>((resolve, reject) => {
    sock.once("error", reject);
    sock.bind(opts.port ?? 0, host, () => resolve());
  });
  drone.port = sock.address().port;

  async function stop() {
    for (const t of timers) {
      clearInterval(t);
      clearTimeout(t);
    }
    timers.length = 0;
    await new Promise<void>((r) => {
      try {
        sock.close(() => r());
      } catch {
        r();
      }
    });
  }
  return drone;
}
