import dgram from "node:dgram";
import { buildPacket, parsePacket } from "./packet";
import { encodeLogData, LOG_IMU_ID, LOG_MVO_ID } from "./log";

// Test helper: a pretend Tello speaking just enough of the binary protocol for the probe.
// Packets from the drone use type byte 0x00: the spec gives no drone-to-client type, and the probe
// must not depend on it.
const FAKE_DRONE_TYPE = 0x00;
export const FAKE_LOG_HEADER_ID = 0x1234;

/** Settings for the pretend binary drone; all optional. */
export interface FakeBinaryDroneOptions {
  host?: string;
  port?: number; // 0 = free port
  /** the type byte that counts as a correct log-header ack (default 0x50) */
  expectedAckType?: number;
  statusIntervalMs?: number;
  logIntervalMs?: number;
}

/** The running pretend drone as the tests see it. */
export interface FakeBinaryDrone {
  port: number;
  /** every datagram received, in order */
  received: Buffer[];
  acked: boolean;
  stop(): Promise<void>;
}

/** A flight status payload: 0.5 m height, imu and down_visual flags set, battery 80 percent. */
function flightStatus(): Uint8Array {
  const p = new Uint8Array(24);
  const dv = new DataView(p.buffer);
  dv.setInt16(0, 5, true); // 0.5 m in dm
  p[10] = 0b00000101; // imu + down_visual
  p[12] = 80;
  return p;
}

/** An MVO record payload whose position grows with the step number, so the probe sees movement. */
function mvoRecord(step: number): Uint8Array {
  const mvo = new Uint8Array(84);
  const dv = new DataView(mvo.buffer);
  dv.setUint16(0, 100 + step, true);
  dv.setInt16(2, 12, true);
  dv.setFloat32(8, step * 0.1, true); // position moves
  dv.setFloat32(12, step * 0.05, true);
  dv.setFloat32(16, -0.5, true);
  dv.setFloat32(20, 0.02, true);
  return mvo;
}

/** A fixed IMU record payload: identity quaternion and a temperature value. */
function imuRecord(): Uint8Array {
  const imu = new Uint8Array(108);
  const idv = new DataView(imu.buffer);
  idv.setFloat32(48, 1, true);
  idv.setInt16(106, 3100, true);
  return imu;
}

/** The pretend drone: answers the connection request, sends status and log data, and checks the log-header ack. */
class FakeBinaryDroneImpl implements FakeBinaryDrone {
  port = 0;
  readonly received: Buffer[] = [];
  acked = false;
  private readonly sock = dgram.createSocket("udp4");
  private readonly timers: NodeJS.Timeout[] = [];
  private client: { address: string; port: number } | undefined;
  private seq = 0;
  private tick = 1000;
  private moves = 0;

  /** Keep the options and the log-header ack type that counts as correct; listen for datagrams. */
  constructor(
    private readonly opts: FakeBinaryDroneOptions,
    private readonly expectedAckType: number,
  ) {
    this.sock.on("message", (msg, rinfo) => this.onMessage(msg, rinfo));
  }

  /** Bind the socket and record the port it got. */
  async bind(host: string): Promise<void> {
    await new Promise<void>((resolve, reject) => {
      this.sock.once("error", reject);
      this.sock.bind(this.opts.port ?? 0, host, () => resolve());
    });
    this.port = this.sock.address().port;
  }

  /** Send a drone-to-client packet; does nothing until a client has connected. */
  private send(id: number, payload: Uint8Array): void {
    if (!this.client) return;
    this.sock.send(
      buildPacket({ type: FAKE_DRONE_TYPE, id, seq: this.seq++ & 0xffff, payload }),
      this.client.port,
      this.client.address,
    );
  }

  /** A log data payload holding one MVO and one IMU record with rising tick counters. */
  private logData(): Uint8Array {
    this.moves++;
    this.tick += 10;
    return encodeLogData([
      { id: LOG_MVO_ID, tick: this.tick, payload: mvoRecord(this.moves) },
      { id: LOG_IMU_ID, tick: this.tick + 1, payload: imuRecord() },
    ]);
  }

  /** Handle a datagram: a connection request starts the show, a correct log-header ack starts log data. */
  private onMessage(msg: Buffer, rinfo: dgram.RemoteInfo): void {
    this.received.push(Buffer.from(msg));
    if (msg.subarray(0, 9).toString("latin1") === "conn_req:") {
      this.onConnReq(msg, rinfo);
      return;
    }
    const p = parsePacket(msg);
    if (p.ok && p.id === 0x1050 && p.type === this.expectedAckType && !this.acked) {
      const want = [0, FAKE_LOG_HEADER_ID & 0xff, FAKE_LOG_HEADER_ID >> 8];
      if (want.every((b, i) => p.payload[i] === b)) {
        this.acked = true;
        this.timers.push(
          setInterval(() => {
            this.send(0x1051, this.logData());
            this.send(0x35, Uint8Array.of(3));
          }, this.opts.logIntervalMs ?? 100),
        );
      }
    }
  }

  /** Answer a connection request; the first one also starts the status stream and sends the log header. */
  private onConnReq(msg: Buffer, rinfo: dgram.RemoteInfo): void {
    const first = !this.client;
    this.client = { address: rinfo.address, port: rinfo.port };
    this.sock.send(Buffer.concat([Buffer.from("conn_ack:"), msg.subarray(9, 11)]), rinfo.port, rinfo.address);
    if (first) {
      this.timers.push(setInterval(() => this.send(0x56, flightStatus()), this.opts.statusIntervalMs ?? 100));
      this.timers.push(
        setTimeout(
          () => this.send(0x1050, Uint8Array.of(FAKE_LOG_HEADER_ID & 0xff, FAKE_LOG_HEADER_ID >> 8, 0, 0)),
          50,
        ),
      );
    }
  }

  /** Stop all timers and close the socket; a socket that is already closed is not an error. */
  async stop(): Promise<void> {
    for (const t of this.timers) {
      clearInterval(t);
      clearTimeout(t);
    }
    this.timers.length = 0;
    await new Promise<void>((r) => {
      try {
        this.sock.close(() => r());
      } catch {
        r();
      }
    });
  }
}

/** Start the pretend binary drone on UDP and resolve once it is listening. */
export async function startFakeBinaryDrone(opts: FakeBinaryDroneOptions = {}): Promise<FakeBinaryDrone> {
  const drone = new FakeBinaryDroneImpl(opts, opts.expectedAckType ?? 0x50);
  await drone.bind(opts.host ?? "127.0.0.1");
  return drone;
}
