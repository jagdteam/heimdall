import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { startFakeBinaryDrone, type FakeBinaryDrone } from "../src/fake-binary-drone";
import { ALLOWED_SEND_IDS, startProbe, type Probe } from "../src/probe";
import { parsePacket } from "../src/packet";

const cleanup: Array<() => Promise<unknown> | void> = [];
afterEach(async () => {
  while (cleanup.length) await cleanup.pop()!();
});

async function until(cond: () => boolean, ms = 4000): Promise<void> {
  const t0 = Date.now();
  while (!cond()) {
    if (Date.now() - t0 > ms) throw new Error("timeout waiting for condition");
    await new Promise((r) => setTimeout(r, 15));
  }
}

async function setup(opts: { expectedAckType?: number; logAckType?: number; ackRetryMs?: number } = {}) {
  const drone: FakeBinaryDrone = await startFakeBinaryDrone({ expectedAckType: opts.expectedAckType });
  cleanup.push(() => drone.stop());
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "probe-test-"));
  const logFile = path.join(dir, "out.jsonl");
  const probe: Probe = await startProbe({
    droneIp: "127.0.0.1",
    dronePort: drone.port,
    localPort: 0,
    logAckType: opts.logAckType,
    ackRetryMs: opts.ackRetryMs,
    logFile,
    print: () => {},
  });
  cleanup.push(() => probe.stop());
  return { drone, probe, logFile };
}

describe("probe against the fake drone (part 1)", () => {
  it("connects", async () => {
    const { probe } = await setup();
    await until(() => probe.state.connected);
    expect(probe.state.connected).toBe(true);
  });

  it("acks the log header and receives log data", async () => {
    const { drone, probe } = await setup();
    await until(() => drone.acked && probe.state.mvo !== undefined);
    expect(probe.state.logAck.workedType).toBe(0x50);
  });

  it("retries the ack once with the other type byte", async () => {
    const { drone, probe } = await setup({ expectedAckType: 0x70, ackRetryMs: 300 });
    await until(() => drone.acked && probe.state.mvo !== undefined);
    expect(probe.state.logAck.workedType).toBe(0x70);
    expect(probe.state.logAck.sent).toEqual([0x50, 0x70]);
  });

  it("decodes MVO position change", async () => {
    const { probe } = await setup();
    await until(() => probe.state.mvoRange.pos_a.max - probe.state.mvoRange.pos_a.min > 0.5);
    const r = probe.state.mvoRange.pos_a;
    expect(r.max).toBeGreaterThan(r.min);
    expect(probe.state.mvo!.uncertainty).toBeGreaterThan(0);
    expect(probe.state.flight!.flags.down_visual).toBe(true);
    expect(probe.state.light).toBeDefined();
  });
});

describe("probe against the fake drone (part 2)", () => {
  it("never sends a disallowed id", async () => {
    const { drone, probe } = await setup();
    await until(() => probe.state.mvo !== undefined && drone.received.length > 8);
    await probe.stop();
    expect(ALLOWED_SEND_IDS.has(0x54)).toBe(false);
    expect(ALLOWED_SEND_IDS.has(0x55)).toBe(false);
    expect(ALLOWED_SEND_IDS.has(0x5c)).toBe(false);
    expect(ALLOWED_SEND_IDS.has(0x5d)).toBe(false);
    let sticks = 0;
    for (const d of drone.received) {
      if (d.subarray(0, 9).toString("latin1") === "conn_req:") continue;
      const p = parsePacket(d);
      expect(p.ok).toBe(true);
      if (!p.ok) continue;
      expect([0x50, 0x1050]).toContain(p.id);
      if (p.id === 0x50) {
        sticks++;
        expect(p.type).toBe(0x60);
        expect(p.payload.length).toBe(11);
      } else {
        expect([0x50, 0x70]).toContain(p.type);
        expect(p.payload.length).toBe(3);
        expect(p.payload[0]).toBe(0);
      }
    }
    expect(sticks).toBeGreaterThan(0);
  });
});

describe("probe against the fake drone (part 3)", () => {
  it("does not send sticks with sticks=false", async () => {
    const drone = await startFakeBinaryDrone({});
    cleanup.push(() => drone.stop());
    const probe = await startProbe({
      droneIp: "127.0.0.1",
      dronePort: drone.port,
      localPort: 0,
      sticks: false,
      print: () => {},
      logFile: path.join(fs.mkdtempSync(path.join(os.tmpdir(), "probe-test-")), "o.jsonl"),
    });
    cleanup.push(() => probe.stop());
    await until(() => probe.state.mvo !== undefined);
    await new Promise((r) => setTimeout(r, 200));
    const ids = drone.received
      .filter((d) => d.subarray(0, 9).toString("latin1") !== "conn_req:")
      .map((d) => (d[5] ?? 0) | ((d[6] ?? 0) << 8));
    expect(ids.every((i) => i === 0x1050)).toBe(true);
  });

  it("writes valid JSON lines incl. raw hex for MVO and IMU", async () => {
    const { probe, logFile } = await setup();
    await until(() => probe.state.mvo !== undefined && probe.state.imu !== undefined);
    const summary = await probe.stop();
    expect(summary.counts).toBeDefined();
    const lines = fs.readFileSync(logFile, "utf8").trim().split("\n");
    expect(lines.length).toBeGreaterThan(3);
    const events = lines.map((l) => JSON.parse(l) as Record<string, unknown>);
    const kinds = new Set(events.map((e) => e.kind));
    for (const k of ["connected", "flight_status", "log_header", "mvo", "imu", "light"]) expect(kinds.has(k)).toBe(true);
    const mvo = events.find((e) => e.kind === "mvo")!;
    expect(typeof mvo.raw_hex).toBe("string");
    expect(typeof events.find((e) => e.kind === "imu")!.raw_hex).toBe("string");
  });
});
