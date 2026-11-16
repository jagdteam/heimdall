import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import { viewModel } from "../src/renderer/view-model";
import type { Snapshot } from "../src/main/controller";
import { FlightController } from "../src/main/controller";
import { harness as baseHarness, registerHarnessCleanup, TAKEOFF_REFUSAL, FLYING_REFUSAL, read, count, files, connectOnGround, flyThenLoseLink } from "./reset-harness";

/** This file's own state port, so test files can run in parallel without clashing. */
const STATE_PORT = 18970;
const harness = (o: { takeoffDelayMs?: number } = {}) => baseHarness(STATE_PORT, o);
registerHarnessCleanup();

describe("FlightController reset (part 1)", () => {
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
});

describe("FlightController reset (part 2)", () => {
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
});

describe("FlightController reset (part 3)", () => {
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
});

describe("FlightController reset (part 4)", () => {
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
});

describe("FlightController reset (part 5)", () => {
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
});

describe("FlightController reset (part 6)", () => {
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
