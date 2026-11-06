import { mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Phase } from "@gjallarhorn/tello-core";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type Snapshot } from "../src/main/controller";
import { FlightRecorder } from "../src/main/flight-recorder";
import { viewModel } from "../src/renderer/view-model";

const STATE_PORT = 18983;
type Ev = Record<string, unknown> & { type: string };

describe("FlightController reset", () => {
  let fake: FakeTello;
  let ctl: FlightController;
  let dir: string;
  let ended: string[];
  let transports: number;

  beforeEach(async () => {
    dir = mkdtempSync(join(tmpdir(), "gj-reset-"));
    ended = [];
    transports = 0;
    fake = await startFakeTello({
      host: "127.0.0.1",
      commandPort: 0,
      stateTargetPort: STATE_PORT,
      stateIntervalMs: 50,
      takeoffDelayMs: 100,
      landDelayMs: 100,
    });
    ctl = new FlightController(
      {
        targets: {
          pretend: { mode: "pretend", droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
          real: { mode: "real", droneIp: "10.9.8.7", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
        },
        initialMode: "pretend",
        createTransport: (t) => {
          transports++;
          return createNodeUdpTransport({
            droneIp: "127.0.0.1",
            commandPort: t.commandPort,
            statePort: STATE_PORT,
            bindAddress: "127.0.0.1",
          });
        },
        session: { link: { degradedMs: 150, lostMs: 300 } },
        recorder: new FlightRecorder({ dir }),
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

  const read = (p: string): Ev[] => readFileSync(p, "utf8").trim().split("\n").map((l) => JSON.parse(l) as Ev);

  async function flyThenLoseLink() {
    expect((await ctl.connect()).ok).toBe(true);
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).not.toBeNull(), { timeout: 1000 });
    expect((await ctl.takeoff()).ok).toBe(true);
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    fake.setStateEnabled(false);
    await vi.waitFor(() => expect(ctl.snapshot().phase).toBe("lost"), { timeout: 3000 });
  }

  it("reset is refused while flying with the link OK", async () => {
    await ctl.connect();
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).not.toBeNull(), { timeout: 1000 });
    await ctl.takeoff();
    expect(ctl.snapshot().basePhase).toBe("flying");
    expect(ctl.snapshot().link).toBe("ok");
    expect(await ctl.reset()).toEqual({ ok: false, message: "Use Land or Emergency while the drone is flying" });
    expect(transports).toBe(1);
    expect(ctl.snapshot().basePhase).toBe("flying");
  });

  it("reset works while flying with the link lost, and a new session connects", async () => {
    await flyThenLoseLink();
    expect(ctl.snapshot().basePhase).toBe("flying");
    expect(viewModel(ctl.snapshot()).canReset).toBe(true);
    fake.setStateEnabled(true);
    expect(await ctl.reset()).toEqual({ ok: true });
    expect(transports).toBe(2);
    expect(ctl.snapshot().basePhase).toBe("sdk");
    await vi.waitFor(() => expect(ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
    expect(ctl.snapshot().mode).toBe("pretend");
    expect(ctl.snapshot().log.map((l) => l.text)).toContain("Reset");
  });

  it("land is accepted after a reset where state reports h > 0", async () => {
    await flyThenLoseLink();
    fake.setStateEnabled(true);
    expect((await ctl.reset()).ok).toBe(true);
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    const vm = viewModel(ctl.snapshot());
    expect(ctl.snapshot().basePhase).toBe("sdk");
    expect(vm.landEnabled).toBe(true);
    expect(vm.emergencyEnabled).toBe(true);
    expect((await ctl.land()).ok).toBe(true);
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).toBe(0), { timeout: 1000 });
  });

  it("emergency is accepted in every phase reachable during a reset", async () => {
    await flyThenLoseLink();
    expect(viewModel(ctl.snapshot()).emergencyEnabled).toBe(true);
    fake.setStateEnabled(true);
    const seen: Array<{ base: string; em: boolean; h: number | null }> = [];
    const t = setInterval(() => {
      const s = ctl.snapshot();
      seen.push({ base: s.basePhase, em: viewModel(s).emergencyEnabled, h: s.heightCm });
    }, 5);
    expect((await ctl.reset()).ok).toBe(true);
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    clearInterval(t);
    for (const s of seen) if (s.base === "sdk" && (s.h ?? 0) > 0) expect(s.em).toBe(true);
    expect(viewModel(ctl.snapshot()).emergencyEnabled).toBe(true);
    expect((await ctl.emergency()).ok).toBe(true);
  });

  it("closes the old flight log and starts a new one", async () => {
    await flyThenLoseLink();
    const first = ctl.snapshot().logPath!;
    fake.setStateEnabled(true);
    await ctl.reset();
    const second = ctl.snapshot().logPath!;
    expect(second).not.toBe(first);
    expect(ended).toEqual([first]);
    expect(readdirSync(dir).filter((f) => f.endsWith(".jsonl"))).toHaveLength(2);
    const before = readFileSync(first, "utf8");
    ctl.uiEvent("land", "button");
    expect(readFileSync(first, "utf8")).toBe(before);
    expect(read(second)[0]).toMatchObject({ type: "session" });
  });

  it("records the reset as a ui event", async () => {
    await ctl.connect();
    const first = ctl.snapshot().logPath!;
    ctl.uiEvent("reset", "button");
    expect((await ctl.reset()).ok).toBe(true);
    expect(read(first).filter((e) => e.type === "ui")).toEqual([expect.objectContaining({ action: "reset" })]);
  });

  it("clears the alert", async () => {
    await ctl.connect();
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).not.toBeNull(), { timeout: 1000 });
    expect((await ctl.land()).ok).toBe(false);
    expect(ctl.snapshot().alert).not.toBeNull();
    expect((await ctl.reset()).ok).toBe(true);
    expect(ctl.snapshot().alert).toBeNull();
  });
});

describe("viewModel canReset", () => {
  const snap = (o: Partial<Snapshot>): Snapshot => ({
    phase: "idle",
    basePhase: "idle",
    link: "ok",
    battery: null,
    heightCm: null,
    log: [],
    droneIp: "192.168.10.1",
    mode: "real",
    wifi: { supported: false, connected: false, ssid: null, onTello: false, signalPct: null },
    hint: null,
    stale: false,
    nonStandardIp: false,
    alert: null,
    logPath: null,
    pending: null,
    landPending: false,
    landSentAtMs: null,
    stickArmEpoch: 0,
    ...o,
  });
  const at = (phase: Phase, basePhase: Phase) =>
    viewModel(snap({ phase, basePhase, link: phase === "lost" ? "lost" : "ok" })).canReset;

  it("is refused while a flying phase has a live link", () => {
    expect(at("takingoff", "takingoff")).toBe(false);
    expect(at("flying", "flying")).toBe(false);
    expect(at("landing", "landing")).toBe(false);
  });

  it("is allowed on the ground, when idle, and when the link is lost", () => {
    expect(at("idle", "idle")).toBe(true);
    expect(at("sdk", "sdk")).toBe(true);
    expect(at("lost", "flying")).toBe(true);
    expect(at("lost", "takingoff")).toBe(true);
    expect(at("lost", "landing")).toBe(true);
  });

  it("keeps Land and Emergency enabled in sdk with h > 0", () => {
    const vm = viewModel(snap({ phase: "sdk", basePhase: "sdk", heightCm: 80 }));
    expect(vm.landEnabled).toBe(true);
    expect(vm.emergencyEnabled).toBe(true);
    expect(vm.canReset).toBe(true);
  });
});
