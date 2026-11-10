import { mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Phase } from "@gjallarhorn/tello-core";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type Snapshot } from "../src/main/controller";
import { FlightRecorder } from "../src/main/flight-recorder";
import { viewModel } from "../src/renderer/view-model";

const STATE_PORT = 18983;
type Ev = Record<string, unknown> & { type: string };

const TAKEOFF_REFUSAL = "Wait for takeoff to finish, or use Emergency";
const FLYING_REFUSAL = "Use Land or Emergency while the drone is flying";

interface H {
  fake: FakeTello;
  ctl: FlightController;
  dir: string;
  ended: string[];
  /** createTransport calls. */
  transports: number;
  /** How many times the real transport was closed. */
  closes: number;
  /** Local command ports of every transport created. */
  localPorts: number[];
  /** While true the transport silently drops the "command" text (the drone never answers it). */
  dropCommand: boolean;
  onSnap?: (s: Snapshot) => void;
}

const live: H[] = [];

async function harness(o: { takeoffDelayMs?: number } = {}): Promise<H> {
  const dir = mkdtempSync(join(tmpdir(), "gj-reset-"));
  const fake = await startFakeTello({
    emergencyReply: true,
    host: "127.0.0.1",
    commandPort: 0,
    stateTargetPort: STATE_PORT,
    stateIntervalMs: 50,
    takeoffDelayMs: o.takeoffDelayMs ?? 100,
    landDelayMs: 100,
  });
  const h = { fake, dir, ended: [], transports: 0, closes: 0, localPorts: [], dropCommand: false } as unknown as H;
  h.ctl = new FlightController(
    {
      targets: {
        pretend: { mode: "pretend", droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
        real: { mode: "real", droneIp: "10.9.8.7", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
      },
      initialMode: "pretend",
      createTransport: async (t) => {
        h.transports++;
        const inner = await createNodeUdpTransport({
          droneIp: "127.0.0.1",
          commandPort: t.commandPort,
          statePort: STATE_PORT,
          bindAddress: "127.0.0.1",
        });
        h.localPorts.push((inner as unknown as { localCommandPort: number }).localCommandPort);
        return {
          send: (port, data) =>
            h.dropCommand && Buffer.from(data).toString("ascii") === "command" ? Promise.resolve() : inner.send(port, data),
          onMessage: (port, handler) => inner.onMessage(port, handler),
          close: () => {
            h.closes++;
            return inner.close();
          },
        };
      },
      session: { link: { degradedMs: 150, lostMs: 300 } },
      recorder: new FlightRecorder({ dir }),
      onSessionEnd: (p) => h.ended.push(p),
    },
    (s) => h.onSnap?.(s),
  );
  live.push(h);
  return h;
}

afterEach(async () => {
  for (const h of live.splice(0)) {
    await h.ctl.close();
    await h.fake.close();
    rmSync(h.dir, { recursive: true, force: true });
  }
});

const read = (p: string): Ev[] => readFileSync(p, "utf8").trim().split("\n").map((l) => JSON.parse(l) as Ev);
const count = (h: H, text: string) => h.fake.received.filter((c) => c === text).length;
const files = (h: H) => readdirSync(h.dir).filter((f) => f.endsWith(".jsonl"));

async function connectOnGround(h: H) {
  expect((await h.ctl.connect()).ok).toBe(true);
  await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).not.toBeNull(), { timeout: 1000 });
}

async function flyThenLoseLink(h: H) {
  await connectOnGround(h);
  expect((await h.ctl.takeoff()).ok).toBe(true);
  await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
  h.fake.setStateEnabled(false);
  await vi.waitFor(() => expect(h.ctl.snapshot().phase).toBe("lost"), { timeout: 3000 });
  expect(h.ctl.snapshot().basePhase).toBe("flying");
}

describe("FlightController reset", () => {
  it("is refused while flying with the link OK", async () => {
    const h = await harness();
    await connectOnGround(h);
    await h.ctl.takeoff();
    expect(h.ctl.snapshot().basePhase).toBe("flying");
    expect(h.ctl.snapshot().link).toBe("ok");
    expect(await h.ctl.reset()).toEqual({ ok: false, message: FLYING_REFUSAL });
    expect(h.transports).toBe(1);
    expect(h.ctl.snapshot().basePhase).toBe("flying");
  });

  it("is refused while takingoff, with the link OK and with the link lost", async () => {
    const h = await harness({ takeoffDelayMs: 2500 });
    await connectOnGround(h);
    void h.ctl.takeoff();
    expect(h.ctl.snapshot().basePhase).toBe("takingoff");
    expect(viewModel(h.ctl.snapshot()).canReset).toBe(false);
    expect(await h.ctl.reset()).toEqual({ ok: false, message: TAKEOFF_REFUSAL });

    h.fake.setStateEnabled(false);
    await vi.waitFor(() => expect(h.ctl.snapshot().phase).toBe("lost"), { timeout: 3000 });
    expect(h.ctl.snapshot().basePhase).toBe("takingoff");
    expect(viewModel(h.ctl.snapshot()).canReset).toBe(false);
    expect(await h.ctl.reset()).toEqual({ ok: false, message: TAKEOFF_REFUSAL });
    expect(h.transports).toBe(1);
  });

  it("is refused in sdk with h > 0 and the link OK", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.fake.setStateEnabled(true);
    expect((await h.ctl.reset()).ok).toBe(true);
    await vi.waitFor(() => expect(h.ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
    await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    expect(h.ctl.snapshot().basePhase).toBe("sdk");
    expect(viewModel(h.ctl.snapshot()).canReset).toBe(false);
    expect(await h.ctl.reset()).toEqual({ ok: false, message: FLYING_REFUSAL });
  });

  it("works while flying with the link lost, and a new session connects", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    expect(viewModel(h.ctl.snapshot()).canReset).toBe(true);
    h.fake.setStateEnabled(true);
    expect(await h.ctl.reset()).toEqual({ ok: true });
    expect(h.ctl.snapshot().basePhase).toBe("sdk");
    await vi.waitFor(() => expect(h.ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
    expect(h.ctl.snapshot().mode).toBe("pretend");
    expect(h.ctl.snapshot().log.map((l) => l.text)).toContain("Reset");
  });

  it("does not close or rebind the socket", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.fake.setStateEnabled(true);
    expect((await h.ctl.reset()).ok).toBe(true);
    expect(h.transports).toBe(1);
    expect(h.localPorts).toHaveLength(1);
    expect(h.closes).toBe(0);
    const before = count(h, "command");
    expect(before).toBe(2); // the same socket sent both sessions' "command"
  });

  it("land is accepted after a reset where state reports h > 0", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.fake.setStateEnabled(true);
    expect((await h.ctl.reset()).ok).toBe(true);
    await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    const vm = viewModel(h.ctl.snapshot());
    expect(h.ctl.snapshot().basePhase).toBe("sdk");
    expect(vm.landEnabled).toBe(true);
    expect(vm.emergencyEnabled).toBe(true);
    expect((await h.ctl.land()).ok).toBe(true);
    await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(0), { timeout: 1000 });
  });

  it("emergency is enabled and accepted at sdk with h > 0", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.fake.setStateEnabled(true);
    expect((await h.ctl.reset()).ok).toBe(true);
    await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    expect(viewModel(h.ctl.snapshot()).emergencyEnabled).toBe(true);
    expect((await h.ctl.emergency()).ok).toBe(true);
  });

  it("emergency and land are enabled and accepted at sdk with h null", async () => {
    const h = await harness();
    await flyThenLoseLink(h); // state stays off, so the new session never sees a height
    expect((await h.ctl.reset()).ok).toBe(true);
    const s = h.ctl.snapshot();
    expect(s.basePhase).toBe("sdk");
    expect(s.heightCm).toBeNull();
    const vm = viewModel(s);
    expect(vm.emergencyEnabled).toBe(true);
    expect(vm.landEnabled).toBe(true);
    expect((await h.ctl.emergency()).ok).toBe(true);
  });

  it("emergency is enabled and accepted right after the discard, with raw bytes reaching the drone", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.fake.setStateEnabled(true);
    let seen: Snapshot | undefined;
    let sent: ReturnType<FlightController["emergency"]> | undefined;
    h.onSnap = (s) => {
      if (!seen && s.basePhase === "idle" && s.log[0]?.text === "Reset") {
        seen = s;
        sent = h.ctl.emergency();
      }
    };
    const before = count(h, "emergency");
    expect((await h.ctl.reset()).ok).toBe(true);
    expect(seen).toBeDefined();
    const vm = viewModel(seen!);
    expect(vm.emergencyEnabled).toBe(true);
    expect(vm.landEnabled).toBe(true);
    expect((await sent!).ok).toBe(true);
    await vi.waitFor(() => expect(count(h, "emergency")).toBe(before + 1), { timeout: 1000 });
  });

  it("emergency and land are enabled and accepted while connecting, with raw bytes reaching the drone", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.dropCommand = true;
    const r = h.ctl.reset();
    await vi.waitFor(() => expect(h.ctl.snapshot().basePhase).toBe("connecting"), { timeout: 1000 });
    const vm = viewModel(h.ctl.snapshot());
    expect(vm.emergencyEnabled).toBe(true);
    expect(vm.landEnabled).toBe(true);
    expect((await h.ctl.emergency()).ok).toBe(true);
    expect((await h.ctl.land()).ok).toBe(true);
    await vi.waitFor(() => expect(count(h, "emergency")).toBe(1), { timeout: 1000 });
    await vi.waitFor(() => expect(count(h, "land")).toBe(1), { timeout: 1000 });
    h.dropCommand = false;
    await r;
  }, 20000);

  it("a reset whose connect times out leaves Emergency and Land live on the kept socket", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.dropCommand = true;
    const res = await h.ctl.reset();
    expect(res.ok).toBe(false);
    const s = h.ctl.snapshot();
    expect(s.basePhase).toBe("idle");
    const vm = viewModel(s);
    expect(vm.connectEnabled).toBe(true);
    expect(vm.emergencyEnabled).toBe(true);
    expect(vm.landEnabled).toBe(true);
    expect((await h.ctl.emergency()).ok).toBe(true);
    expect((await h.ctl.land()).ok).toBe(true);
    await vi.waitFor(() => expect(count(h, "emergency")).toBe(1), { timeout: 1000 });
    await vi.waitFor(() => expect(count(h, "land")).toBe(1), { timeout: 1000 });
    expect(h.closes).toBe(0);
    h.dropCommand = false;
    expect((await h.ctl.connect()).ok).toBe(true);
  }, 25000);

  it("a reset during connecting, and a double reset, end with exactly one new session", async () => {
    const h = await harness();
    h.dropCommand = true;
    const first = h.ctl.connect();
    await vi.waitFor(() => expect(h.ctl.snapshot().basePhase).toBe("connecting"), { timeout: 1000 });
    const r1 = h.ctl.reset();
    const r2 = h.ctl.reset();
    h.dropCommand = false;
    expect(r2).toBe(r1);
    expect((await r1).ok).toBe(true);
    expect((await first).ok).toBe(false);
    expect(h.ctl.snapshot().basePhase).toBe("sdk");
    expect(h.transports).toBe(1);
    expect(count(h, "command")).toBe(1);
    expect(files(h)).toHaveLength(2);
  });

  it("closes the old flight log and starts a new one", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    const first = h.ctl.snapshot().logPath!;
    h.fake.setStateEnabled(true);
    await h.ctl.reset();
    const second = h.ctl.snapshot().logPath!;
    expect(second).not.toBe(first);
    expect(h.ended).toEqual([first]);
    expect(files(h)).toHaveLength(2);
    const before = readFileSync(first, "utf8");
    h.ctl.uiEvent("land", "button");
    expect(readFileSync(first, "utf8")).toBe(before);
    expect(read(second)[0]).toMatchObject({ type: "session" });
  });

  it("records the reset as a ui event", async () => {
    const h = await harness();
    await h.ctl.connect();
    const first = h.ctl.snapshot().logPath!;
    h.ctl.uiEvent("reset", "button");
    expect((await h.ctl.reset()).ok).toBe(true);
    expect(read(first).filter((e) => e.type === "ui")).toEqual([expect.objectContaining({ action: "reset" })]);
  });

  it("clears the alert", async () => {
    const h = await harness();
    await connectOnGround(h);
    expect((await h.ctl.land()).ok).toBe(false);
    expect(h.ctl.snapshot().alert).not.toBeNull();
    await vi.waitFor(() => expect(h.ctl.snapshot().mayBeAirborne).toBe(false), { timeout: 1000 }); // a fresh h == 0 clears it
    expect((await h.ctl.reset()).ok).toBe(true);
    expect(h.ctl.snapshot().alert).toBeNull();
  });
});

describe("mayBeAirborne", () => {
  it("starts false on the ground and turns true on takeoff", async () => {
    const h = await harness();
    await connectOnGround(h);
    expect(h.ctl.snapshot().mayBeAirborne).toBe(false);
    await h.ctl.takeoff();
    expect(h.ctl.snapshot().mayBeAirborne).toBe(true);
  });

  it("survives a reset", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    expect(h.ctl.snapshot().mayBeAirborne).toBe(true);
    expect((await h.ctl.reset()).ok).toBe(true);
    expect(h.ctl.snapshot().mayBeAirborne).toBe(true);
  });

  it("an acknowledged land does not clear it at once; fresh h == 0 samples do", async () => {
    const h = await harness();
    await connectOnGround(h);
    await h.ctl.takeoff();
    expect((await h.ctl.land()).ok).toBe(true);
    expect(h.ctl.snapshot().mayBeAirborne).toBe(true);
    await vi.waitFor(() => expect(h.ctl.snapshot().mayBeAirborne).toBe(false), { timeout: 1000 });
  });

  it("an acknowledged emergency does not clear it at once; fresh h == 0 samples do", async () => {
    const h = await harness();
    await connectOnGround(h);
    await h.ctl.takeoff();
    expect((await h.ctl.emergency()).ok).toBe(true);
    expect(h.ctl.snapshot().mayBeAirborne).toBe(true);
    await vi.waitFor(() => expect(h.ctl.snapshot().mayBeAirborne).toBe(false), { timeout: 1000 });
  });

  it("clears on a fresh h == 0, not on a raw send that nobody acknowledged", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.fake.setStateEnabled(true);
    h.dropCommand = true; // the new session stays connecting, so only raw sends and state reach us
    const r = h.ctl.reset();
    await vi.waitFor(() => expect(h.ctl.snapshot().basePhase).toBe("connecting"), { timeout: 1000 });
    await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    expect(h.ctl.snapshot().mayBeAirborne).toBe(true);
    expect((await h.ctl.land()).ok).toBe(true);
    expect(h.ctl.snapshot().mayBeAirborne).toBe(true); // sent, not acknowledged, drone still up
    await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(0), { timeout: 2000 });
    await vi.waitFor(() => expect(h.ctl.snapshot().mayBeAirborne).toBe(false), { timeout: 2000 });
    h.dropCommand = false;
    await r;
  }, 20000);
});

describe("viewModel canReset and mayBeAirborne", () => {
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
    mayBeAirborne: false,
    motorsDown: false,
    ...o,
  });
  const at = (phase: Phase, basePhase: Phase, mayBeAirborne = false) =>
    viewModel(snap({ phase, basePhase, mayBeAirborne, link: phase === "lost" ? "lost" : "ok" })).canReset;

  it("is refused in takingoff whatever the link", () => {
    expect(at("takingoff", "takingoff")).toBe(false);
    expect(at("lost", "takingoff")).toBe(false);
  });

  it("is refused with a live link while flying, landing or possibly airborne", () => {
    expect(at("flying", "flying")).toBe(false);
    expect(at("landing", "landing")).toBe(false);
    expect(at("sdk", "sdk", true)).toBe(false);
  });

  it("is allowed on the ground, when idle or connecting, and when the link is lost", () => {
    expect(at("idle", "idle")).toBe(true);
    expect(at("idle", "idle", true)).toBe(true);
    expect(at("connecting", "connecting", true)).toBe(true);
    expect(at("sdk", "sdk")).toBe(true);
    expect(at("lost", "flying")).toBe(true);
    expect(at("lost", "landing")).toBe(true);
    expect(at("lost", "sdk", true)).toBe(true);
  });

  it("enables Land and Emergency in idle, connecting and sdk with h null while mayBeAirborne", () => {
    for (const p of ["idle", "connecting", "sdk"] as const) {
      const on = viewModel(snap({ phase: p, basePhase: p, mayBeAirborne: true }));
      expect(on.landEnabled).toBe(true);
      expect(on.emergencyEnabled).toBe(true);
      const off = viewModel(snap({ phase: p, basePhase: p, mayBeAirborne: false }));
      expect(off.landEnabled).toBe(false);
      expect(off.emergencyEnabled).toBe(false);
    }
  });

  it("keeps Land and Emergency enabled in sdk with h > 0", () => {
    const vm = viewModel(snap({ phase: "sdk", basePhase: "sdk", heightCm: 80 }));
    expect(vm.landEnabled).toBe(true);
    expect(vm.emergencyEnabled).toBe(true);
  });
});
