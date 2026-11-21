import { describe, expect, it, vi } from "vitest";
import { viewModel } from "../src/renderer/view-model";
import { harness, registerHarnessCleanup, flyThenLoseLink, events, type H } from "./hardening-harness";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

registerHarnessCleanup();

describe("confirmOnGround", () => {
  it("is refused with a live link", async () => {
    const h = await harness();
    expect((await h.ctl.connect()).ok).toBe(true);
    await vi.waitFor(() => expect(h.ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
    await h.ctl.takeoff();
    expect(h.ctl.snapshot().mayBeAirborne).toBe(true);
    const r = await h.ctl.confirmOnGround();
    expect(r.ok).toBe(false);
    expect(h.ctl.snapshot().mayBeAirborne).toBe(true);
    expect(viewModel(h.ctl.snapshot()).showConfirmGround).toBe(false);
  });

  it("is refused when the flag is not set", async () => {
    const h = await harness();
    expect((await h.ctl.confirmOnGround()).ok).toBe(false);
  });

  it("works with the link lost: clears the flag and logs it", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    expect(viewModel(h.ctl.snapshot()).showConfirmGround).toBe(true);
    h.ctl.uiEvent("confirm-ground", "button");
    expect(await h.ctl.confirmOnGround()).toEqual({ ok: true });
    const s = h.ctl.snapshot();
    expect(s.mayBeAirborne).toBe(false);
    expect(s.log.map((l) => l.text)).toContain("Pilot confirmed the drone is on the ground");
    expect(viewModel(s).showConfirmGround).toBe(false);
    expect(events(h).some((e) => e.type === "ui" && e.action === "confirm-ground")).toBe(true);
  });
});

describe("closeSafely with the link lost", () => {
  it("sends land once, waits at most about 5 s, then closes", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    const t0 = Date.now();
    await h.ctl.closeSafely(); // default wait is much longer
    const took = Date.now() - t0;
    expect(took).toBeGreaterThanOrEqual(4500);
    expect(took).toBeLessThan(8000);
    expect(h.fake.received.filter((c) => c === "land")).toHaveLength(1);
    expect(h.closes).toBe(1);
  }, 20000);
});

type HF = H & { failSent?: boolean };
describe("raw send failure and the alert across a reset", () => {
  async function failRawLandDuringReset(h: HF) {
    await flyThenLoseLink(h);
    h.failSend = true;
    h.onSnap = (s) => {
      if (s.basePhase === "idle" && s.log[0]?.text === "Reset" && !h.failSent) {
        h.failSent = true;
        void h.ctl.land();
      }
    };
    expect((await h.ctl.reset()).ok).toBe(true);
    h.onSnap = undefined;
  }


  it("a raw send that fails sets an alert and logs an error line", async () => {
    const h = (await harness()) as HF;
    await failRawLandDuringReset(h);
    await vi.waitFor(() => expect(h.ctl.snapshot().alert).toMatch(/^LAND NOT SENT/), { timeout: 1000 });
    expect(events(h).filter((e) => e.type === "log" && e.level === "error" && String(e.text).startsWith("Could not send"))).not.toHaveLength(0);
  });

  it("the emergency variant says EMERGENCY NOT SENT", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.failSend = true;
    h.dropCommand = true;
    await h.ctl.reset(); // times out, idle session
    expect((await h.ctl.emergency()).ok).toBe(false);
    expect(h.ctl.snapshot().alert).toMatch(/^EMERGENCY NOT SENT/);
  }, 25000);

  it("the alert is kept across a reset while airborne, and cleared when not", async () => {
    const h = (await harness()) as HF;
    await failRawLandDuringReset(h);
    await vi.waitFor(() => expect(h.ctl.snapshot().alert).not.toBeNull(), { timeout: 1000 });
    h.failSend = false;
    expect(h.ctl.snapshot().mayBeAirborne).toBe(true);
    expect((await h.ctl.reset()).ok).toBe(true); // state is still off, so the link is lost and reset is allowed
    expect(h.ctl.snapshot().alert).toMatch(/^LAND NOT SENT/);
    // the drone is back on the ground (confirmed by the pilot): now a reset clears the alert
    expect((await h.ctl.confirmOnGround()).ok).toBe(true);
    expect((await h.ctl.reset()).ok).toBe(true);
    expect(h.ctl.snapshot().alert).toBeNull();
  });
});

describe("transportError", () => {
  it("records at most one error event per second and keeps one on-screen line", async () => {
    const h = await harness();
    expect((await h.ctl.connect()).ok).toBe(true);
    for (let i = 0; i < 6; i++) for (const fn of [...h.errorHandlers]) fn(new Error("boom"));
    const lines = () => h.ctl.snapshot().log.filter((l) => l.text === "Network error: boom").length;
    expect(lines()).toBe(1);
    expect(events(h).filter((e) => e.type === "error" && e.message === "boom")).toHaveLength(1);
    await wait(1100);
    for (const fn of [...h.errorHandlers]) fn(new Error("boom"));
    expect(events(h).filter((e) => e.type === "error" && e.message === "boom")).toHaveLength(2);
  });
});

describe("setMode and disconnect during a reset", () => {
  it("are refused with Reset in progress", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.dropCommand = true;
    const r = h.ctl.reset();
    expect(await h.ctl.setMode("real")).toEqual({ ok: false, message: "Reset in progress" });
    expect(await h.ctl.disconnect()).toEqual({ ok: false, message: "Reset in progress" });
    h.dropCommand = false;
    await r;
  }, 20000);
});
