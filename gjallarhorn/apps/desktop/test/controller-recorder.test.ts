import { mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController } from "../src/main/controller";
import { FlightRecorder } from "../src/main/flight-recorder";

const STATE_PORT = 18997;
type Ev = Record<string, unknown> & { type: string };

describe("FlightController flight recording", () => {
  let fake: FakeTello;
  let ctl: FlightController;
  let dir: string;
  let ended: string[];

  beforeEach(async () => {
    dir = mkdtempSync(join(tmpdir(), "gj-ctl-rec-"));
    ended = [];
    fake = await startFakeTello({
      host: "127.0.0.1",
      commandPort: 0,
      stateSendPort: STATE_PORT,
      takeoffDelayMs: 100,
      landDelayMs: 100,
      moveDelayMs: 100,
    });
    ctl = new FlightController(
      {
        endpoints: {
          pretend: { mode: "pretend", droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
          real: { mode: "real", droneIp: "10.9.8.7", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
        },
        initialMode: "pretend",
        createTransport: (t) =>
          createNodeUdpTransport({
            droneIp: "127.0.0.1",
            commandPort: t.commandPort,
            statePort: STATE_PORT,
            bindAddress: "127.0.0.1",
          }),
        session: { link: { degradedMs: 150, lostMs: 300 } },
        recorder: new FlightRecorder({ dir }),
        appVersion: "9.9.9",
        onSessionEnd: (p) => ended.push(p),
      },
      () => {},
    );
  });

  afterEach(async () => {
    await ctl.close();
    await fake.close();
    rmSync(dir, { recursive: true, force: true });
  });

  const read = (p: string): Ev[] =>
    readFileSync(p, "utf8").trim().split("\n").map((l) => JSON.parse(l) as Ev);
  const files = () => readdirSync(dir).filter((f) => f.endsWith(".jsonl")).sort();

  it("records a connect, takeoff, land session", async () => {
    expect((await ctl.connect()).ok).toBe(true);
    ctl.uiEvent("connect", "button");
    ctl.uiEvent("bogus", "button");
    ctl.uiEvent("land", "nowhere");
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).not.toBeNull(), { timeout: 1000 });
    expect((await ctl.takeoff()).ok).toBe(true);
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    expect((await ctl.land()).ok).toBe(true);
    const path = ctl.snapshot().logPath!;
    expect(path).toMatch(/flight-.*\.jsonl$/);
    await vi.waitFor(() => expect(ctl.snapshot().mayBeAirborne).toBe(false), { timeout: 1000 });
    expect((await ctl.disconnect()).ok).toBe(true);

    const ev = read(path);
    expect(ev[0]).toMatchObject({ type: "session", mode: "pretend", droneIp: "127.0.0.1", appVersion: "9.9.9" });
    expect(ev.filter((e) => e.type === "ui")).toEqual([
      expect.objectContaining({ action: "connect", source: "button" }),
    ]);
    const sends = ev.filter((e) => e.type === "send").map((e) => e.text);
    expect(sends).toEqual(expect.arrayContaining(["command", "takeoff", "land"]));
    expect(ev.some((e) => e.type === "recv" && e.text === "ok")).toBe(true);
    const results = ev.filter((e) => e.type === "result");
    expect(results.map((e) => e.command)).toEqual(["command", "takeoff", "land"]);
    expect(results.every((e) => e.ok === true && typeof e.latencyMs === "number")).toBe(true);
    const states = ev.filter((e) => e.type === "state");
    expect(states.length).toBeGreaterThan(0);
    expect(states.some((e) => typeof e.h === "number" && e.h === 80)).toBe(true);
    expect(typeof states[0]!.raw).toBe("string");
    expect(states[0]).not.toHaveProperty("extra");
    expect(ev.filter((e) => e.type === "phase").map((e) => e.basePhase)).toEqual(
      expect.arrayContaining(["sdk", "flying"]),
    );
    expect(ended).toEqual([path]);

    // closed: nothing more is appended
    const before = readFileSync(path, "utf8");
    ctl.uiEvent("land", "button");
    expect(readFileSync(path, "utf8")).toBe(before);
  });

  it("makes a second file for a second connect", async () => {
    await ctl.connect();
    const first = ctl.snapshot().logPath;
    await ctl.disconnect();
    await ctl.connect();
    const second = ctl.snapshot().logPath;
    expect(second).not.toBe(first);
    await ctl.disconnect();
    expect(files()).toHaveLength(2);
    expect(ended).toHaveLength(2);
  });

  it("records wifi changes during a session", async () => {
    await ctl.connect();
    ctl.setWifi({ supported: true, connected: true, ssid: "TELLO-ABC", onTello: true, signalPct: 71 });
    const path = ctl.snapshot().logPath!;
    await ctl.disconnect();
    expect(read(path).filter((e) => e.type === "wifi").pop()).toMatchObject({ ssid: "TELLO-ABC", signalPct: 71 });
  });
});
