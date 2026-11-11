import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type DroneEndpoint } from "../src/main/controller";
import { FlightRecorder } from "../src/main/flight-recorder";
import { viewModel } from "../src/renderer/view-model";

const STATE_PORT = 18980;
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

// ---------- scripted transport: the test feeds the state packets ----------

function stateText(h: number): string {
  return `pitch:0;roll:0;yaw:0;vgx:0;vgy:0;vgz:0;templ:60;temph:62;tof:10;h:${h};bat:90;baro:1.0;time:0;agx:0;agy:0;agz:-999;`;
}

function scripted() {
  const handlers = new Map<number, Set<(d: Uint8Array) => void>>();
  const sent: string[] = [];
  const transport: UdpTransport = {
    send: async (port, data) => {
      const text = Buffer.from(data).toString("ascii");
      if (text.startsWith("rc ")) return;
      sent.push(text);
      setTimeout(() => {
        for (const h of [...(handlers.get(port) ?? [])]) h(new TextEncoder().encode("ok"));
      }, 0);
    },
    onMessage: (port, handler) => {
      let set = handlers.get(port);
      if (!set) handlers.set(port, (set = new Set()));
      set.add(handler);
      return () => {
        set!.delete(handler);
      };
    },
    close: async () => {},
  };
  const feed = (h: number) => {
    for (const fn of [...(handlers.get(STATE_PORT) ?? [])]) fn(new TextEncoder().encode(stateText(h)));
  };
  return { transport, feed, sent };
}

function scriptedController() {
  const s = scripted();
  const endpoint: DroneEndpoint = { mode: "pretend", droneIp: "127.0.0.1", commandPort: 8889, localCommandPort: 0, statePort: STATE_PORT };
  const ctl = new FlightController(
    {
      endpoints: { pretend: endpoint, real: { ...endpoint, mode: "real" } },
      initialMode: "pretend",
      createTransport: async () => s.transport,
      session: { link: { degradedMs: 5000, lostMs: 10000 } },
    },
    () => {},
  );
  return { ctl, ...s };
}

describe("mayBeAirborne clears only after 3 consecutive fresh h == 0 samples", () => {
  it("survives 1 or 2 samples and clears on the third", async () => {
    const t = scriptedController();
    try {
      expect((await t.ctl.connect()).ok).toBe(true);
      t.feed(50);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(false);
    } finally {
      await t.ctl.close();
    }
  });

  it("an h > 0 sample resets the count", async () => {
    const t = scriptedController();
    try {
      await t.ctl.connect();
      t.feed(50);
      t.feed(0);
      t.feed(0);
      t.feed(50);
      t.feed(0);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(false);
    } finally {
      await t.ctl.close();
    }
  });

  it("h == 0 samples received while takingoff, flying or landing never count", async () => {
    const t = scriptedController();
    try {
      await t.ctl.connect();
      t.feed(0);
      expect((await t.ctl.takeoff()).ok).toBe(true);
      expect(t.ctl.snapshot().basePhase).toBe("flying");
      for (let i = 0; i < 6; i++) t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
    } finally {
      await t.ctl.close();
    }
  });

  it("a late land or emergency ok does not clear it", async () => {
    const t = scriptedController();
    try {
      await t.ctl.connect();
      t.feed(0);
      await t.ctl.takeoff();
      expect((await t.ctl.land()).ok).toBe(true);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      expect((await t.ctl.takeoff()).ok).toBe(true);
      expect((await t.ctl.emergency()).ok).toBe(true);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      t.feed(0);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(false);
    } finally {
      await t.ctl.close();
    }
  });
});

// ---------- real UDP against the fake drone ----------

interface H {
  fake: FakeTello;
  ctl: FlightController;
  dir: string;
  closes: number;
  dropCommand: boolean;
  /** While true, land and emergency sends reject. */
  failSend: boolean;
  errorHandlers: Set<(e: Error) => void>;
  onSnap?: (s: import("../src/main/controller").Snapshot) => void;
}

const live: H[] = [];

async function harness(): Promise<H> {
  const dir = mkdtempSync(join(tmpdir(), "gj-hard-"));
  const fake = await startFakeTello({
    host: "127.0.0.1",
    commandPort: 0,
    stateSendPort: STATE_PORT,
    stateIntervalMs: 50,
    takeoffDelayMs: 100,
    landDelayMs: 100,
  });
  const h = { fake, dir, closes: 0, dropCommand: false, failSend: false, errorHandlers: new Set() } as unknown as H;
  h.ctl = new FlightController(
    {
      endpoints: {
        pretend: { mode: "pretend", droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
        real: { mode: "real", droneIp: "10.9.8.7", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
      },
      initialMode: "pretend",
      createTransport: async (t) => {
        const inner = await createNodeUdpTransport({
          droneIp: "127.0.0.1",
          commandPort: t.commandPort,
          statePort: STATE_PORT,
          bindAddress: "127.0.0.1",
        });
        const wrapped: UdpTransport & { onError: (fn: (e: Error) => void) => () => void } = {
          send: (port, data) => {
            const text = Buffer.from(data).toString("ascii");
            if (h.dropCommand && text === "command") return Promise.resolve();
            if (h.failSend && (text === "land" || text === "emergency")) return Promise.reject(new Error("socket gone"));
            return inner.send(port, data);
          },
          onMessage: (port, handler) => inner.onMessage(port, handler),
          close: () => {
            h.closes++;
            return inner.close();
          },
          onError: (fn) => {
            h.errorHandlers.add(fn);
            return () => h.errorHandlers.delete(fn);
          },
        };
        return wrapped;
      },
      session: { link: { degradedMs: 150, lostMs: 300 } },
      recorder: new FlightRecorder({ dir }),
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

async function flyThenLoseLink(h: H) {
  expect((await h.ctl.connect()).ok).toBe(true);
  await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).not.toBeNull(), { timeout: 1000 });
  expect((await h.ctl.takeoff()).ok).toBe(true);
  await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
  h.fake.setStateEnabled(false);
  await vi.waitFor(() => expect(h.ctl.snapshot().phase).toBe("lost"), { timeout: 3000 });
}

const events = (h: H) =>
  readFileSync(h.ctl.snapshot().logPath!, "utf8").trim().split("\n").map((l) => JSON.parse(l) as Record<string, unknown>);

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
