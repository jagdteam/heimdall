import { describe, expect, it, vi } from "vitest";
import type { Phase } from "@gjallarhorn/tello-core";
import type { Snapshot } from "../src/main/controller";
import { viewModel } from "../src/renderer/view-model";
import { harness as baseHarness, registerHarnessCleanup, connectOnGround, flyThenLoseLink } from "./reset-harness";

/** This file's own state port, so test files can run in parallel without clashing. */
const STATE_PORT = 18971;
const harness = (o: { takeoffDelayMs?: number } = {}) => baseHarness(STATE_PORT, o);
registerHarnessCleanup();

describe("mayBeAirborne (part 1)", () => {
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
});

describe("mayBeAirborne (part 2)", () => {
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

describe("viewModel canReset and mayBeAirborne (part 1)", () => {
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
    videoOn: false,
    videoRecording: false,
    videoSinceMs: null,
    relayPort: 11112,
    recording: false,
    hold: { state: "off", reason: null },
    home: { state: "off", reason: null, targetDs: null },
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
});

describe("viewModel canReset and mayBeAirborne (part 2)", () => {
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
    videoOn: false,
    videoRecording: false,
    videoSinceMs: null,
    relayPort: 11112,
    recording: false,
    hold: { state: "off", reason: null },
    home: { state: "off", reason: null, targetDs: null },
    ...o,
  });

  const at = (phase: Phase, basePhase: Phase, mayBeAirborne = false) =>
    viewModel(snap({ phase, basePhase, mayBeAirborne, link: phase === "lost" ? "lost" : "ok" })).canReset;

  it("is allowed on the ground, when idle or connecting, and when the link is lost", () => {
    expect(at("idle", "idle")).toBe(true);
    expect(at("idle", "idle", true)).toBe(true);
    expect(at("connecting", "connecting", true)).toBe(true);
    expect(at("sdk", "sdk")).toBe(true);
    expect(at("lost", "flying")).toBe(true);
    expect(at("lost", "landing")).toBe(true);
    expect(at("lost", "sdk", true)).toBe(true);
  });
});

describe("viewModel canReset and mayBeAirborne (part 3)", () => {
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
    videoOn: false,
    videoRecording: false,
    videoSinceMs: null,
    relayPort: 11112,
    recording: false,
    hold: { state: "off", reason: null },
    home: { state: "off", reason: null, targetDs: null },
    ...o,
  });

  const at = (phase: Phase, basePhase: Phase, mayBeAirborne = false) =>
    viewModel(snap({ phase, basePhase, mayBeAirborne, link: phase === "lost" ? "lost" : "ok" })).canReset;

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
