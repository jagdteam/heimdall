import dgram from "node:dgram";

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
  close(): Promise<void>;
}

const MOVE = /^(up|down|left|right|forward|back|cw|ccw|flip)\s+\S+$/;

export async function startFakeTello(opts: FakeTelloOptions = {}): Promise<FakeTello> {
  const host = opts.host ?? "127.0.0.1";
  const stateTargetPort = opts.stateTargetPort ?? 8890;
  const stateIntervalMs = opts.stateIntervalMs ?? 100;
  const takeoffDelayMs = opts.takeoffDelayMs ?? 1500;
  const landDelayMs = opts.landDelayMs ?? 1500;
  const moveDelayMs = opts.moveDelayMs ?? 500;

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
  let closed = false;
  let pending: ReturnType<typeof setTimeout> | undefined;
  let stateTimer: ReturnType<typeof setInterval> | undefined;
  let stateAddress = host;

  const reply = (text: string, port: number, address: string) => {
    if (closed) return;
    sock.send(text, port, address);
  };

  const stateText = () => {
    const h = flying ? 80 : 0;
    const tof = flying ? 90 : 10;
    return `pitch:0;roll:0;yaw:0;vgx:0;vgy:0;vgz:0;templ:83;temph:85;tof:${tof};h:${h};bat:87;baro:-60.08;time:0;agx:0.00;agy:0.00;agz:-1000.00;\r\n`;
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
      flying = false;
      return reply("ok", port, address);
    }
    if (busy) return reply("error", port, address);
    if (text === "takeoff") {
      if (flying) return reply("error", port, address);
      return later(takeoffDelayMs, () => {
        flying = true;
        reply("ok", port, address);
      });
    }
    if (text === "land") {
      if (!flying) return reply("error", port, address);
      return later(landDelayMs, () => {
        flying = false;
        reply("ok", port, address);
      });
    }
    if (text === "streamon" || text === "streamoff" || /^speed\s+\S+$/.test(text)) {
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
    setStateEnabled(on: boolean) {
      stateEnabled = on;
    },
    close() {
      if (closed) return Promise.resolve();
      closed = true;
      if (pending) clearTimeout(pending);
      if (stateTimer) clearInterval(stateTimer);
      return new Promise<void>((r) => sock.close(() => r()));
    },
  };
}
