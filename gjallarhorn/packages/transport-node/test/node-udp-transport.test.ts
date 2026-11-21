import { describe, it, expect, afterEach, beforeEach } from "vitest";
import dgram from "node:dgram";
import { createNodeUdpTransport, type NodeUdpTransport } from "../src/index";

// Ports are picked per test by binding throwaway sockets to port 0, so the suite never
// collides with a running app or fake drone.
let STATE = 0;
let VIDEO = 0;
let BLOCK = 0;

async function freePorts(n: number): Promise<number[]> {
  const socks = await Promise.all(
    Array.from({ length: n }, () => new Promise<dgram.Socket>((resolve, reject) => {
      const s = dgram.createSocket("udp4");
      s.once("error", reject);
      s.bind(0, "127.0.0.1", () => resolve(s));
    })),
  );
  const ports = socks.map((s) => s.address().port);
  await Promise.all(socks.map((s) => new Promise<void>((r) => s.close(() => r()))));
  return ports;
}

function bindDrone(): Promise<dgram.Socket> {
  return new Promise((resolve, reject) => {
    const s = dgram.createSocket("udp4");
    s.once("error", reject);
    s.bind(0, "127.0.0.1", () => resolve(s));
  });
}
const closeSock = (s: dgram.Socket) => new Promise<void>((r) => { try { s.close(() => r()); } catch { r(); } });
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const text = (d: Uint8Array) => Buffer.from(d).toString("ascii");
const sendTo = (s: dgram.Socket, port: number, msg: string) =>
  new Promise<void>((res, rej) => s.send(msg, port, "127.0.0.1", (e) => (e ? rej(e) : res())));

let drone: dgram.Socket;

let t: NodeUdpTransport | undefined;

beforeEach(async () => {
  [STATE, VIDEO, BLOCK] = (await freePorts(3)) as [number, number, number];
});

afterEach(async () => {
  await t?.close();
  t = undefined;
  await closeSock(drone);
});

async function setup(extra: Parameters<typeof createNodeUdpTransport>[0] = {}) {
  drone = await bindDrone();
  const port = drone.address().port;
  t = await createNodeUdpTransport({ droneIp: "127.0.0.1", commandPort: port, bindAddress: "127.0.0.1", statePort: STATE, videoPort: VIDEO, ...extra });
  return port;
}

describe("NodeUdpTransport (part 1)", () => {
  it("send reaches the drone socket", async () => {
    const port = await setup();
    const got = new Promise<string>((r) => drone.once("message", (m) => r(m.toString())));
    await t!.send(port, new TextEncoder().encode("command"));
    expect(await got).toBe("command");
  });

  it("a drone reply reaches the command-port handler", async () => {
    const port = await setup();
    const got = new Promise<string>((r) => t!.onMessage(port, (d) => r(text(d))));
    drone.once("message", (_m, rinfo) => drone.send("ok", rinfo.port, rinfo.address));
    await t!.send(port, new TextEncoder().encode("command"));
    expect(await got).toBe("ok");
  });

  it("state socket receives datagrams sent to its port", async () => {
    await setup();
    const got = new Promise<string>((r) => t!.onMessage(STATE, (d) => r(text(d))));
    await wait(50);
    await sendTo(drone, STATE, "h:0;bat:87;");
    expect(await got).toBe("h:0;bat:87;");
  });

  it("video socket receives datagrams sent to its port", async () => {
    await setup();
    const got = new Promise<string>((r) => t!.onMessage(VIDEO, (d) => r(text(d))));
    await wait(50);
    await sendTo(drone, VIDEO, "vid");
    expect(await got).toBe("vid");
  });

  it("unsubscribe stops delivery", async () => {
    await setup();
    const seen: string[] = [];
    const off = t!.onMessage(STATE, (d) => seen.push(text(d)));
    await wait(50);
    off();
    await sendTo(drone, STATE, "x");
    await wait(100);
    expect(seen).toEqual([]);
  });
});

describe("NodeUdpTransport (part 2)", () => {
  it("drops datagrams whose source is not the drone ip", async () => {
    await setup({ droneIp: "10.255.255.1" });
    const seen: string[] = [];
    t!.onMessage(STATE, (d) => seen.push(text(d)));
    await wait(50);
    await sendTo(drone, STATE, "nope");
    await wait(150);
    expect(seen).toEqual([]);
  });

  it("throws RangeError for an unknown port", async () => {
    await setup();
    expect(() => t!.onMessage(9999, () => {})).toThrow(RangeError);
  });

  it("reports state-socket bind errors to onError handlers", async () => {
    await setup();
    const blocker = dgram.createSocket("udp4");
    await new Promise<void>((r) => blocker.bind(BLOCK, "127.0.0.1", () => r()));
    await t!.close();
    t = await createNodeUdpTransport({ droneIp: "127.0.0.1", commandPort: 1, bindAddress: "127.0.0.1", statePort: BLOCK, videoPort: VIDEO });
    const err = new Promise<Error>((r) => t!.onError(r));
    t.onMessage(BLOCK, () => {});
    expect(await err).toBeInstanceOf(Error);
    await closeSock(blocker);
  });

  it("close is idempotent and send after close rejects", async () => {
    const port = await setup();
    await t!.close();
    await t!.close();
    await expect(t!.send(port, new Uint8Array([1]))).rejects.toThrow();
  });
});
