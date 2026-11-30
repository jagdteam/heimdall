import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type Snapshot } from "../src/main/controller";
import { FlightRecorder } from "../src/main/flight-recorder";
import { viewModel } from "../src/renderer/view-model";

const STATE_PORT = 18981;
const LAND_FIRST = "Land first: the drone may still be in the air";

interface H {
  fake: FakeTello;
  ctl: FlightController;
  dir: string;
  closes: number;
  dropCommand: boolean;
  onSnap?: (s: Snapshot) => void;
}

const live: H[] = [];

async function harness(): Promise<H> {
  const dir = mkdtempSync(join(tmpdir(), "gj-guards-"));
  const fake = await startFakeTello({
    host: "127.0.0.1",
    commandPort: 0,
    stateSendPort: STATE_PORT,
    stateIntervalMs: 50,
    takeoffDelayMs: 100,
    landDelayMs: 100,
  });
  const h = { fake, dir, closes: 0, dropCommand: false } as unknown as H;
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

const count = (h: H, text: string) => h.fake.received.filter((c) => c === text).length;

async function flyThenLoseLink(h: H) {
  expect((await h.ctl.connect()).ok).toBe(true);
  await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).not.toBeNull(), { timeout: 1000 });
  expect((await h.ctl.takeoff()).ok).toBe(true);
  await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
  h.fake.setStateEnabled(false);
  await vi.waitFor(() => expect(h.ctl.snapshot().phase).toBe("lost"), { timeout: 3000 });
  expect(h.ctl.snapshot().basePhase).toBe("flying");
}

describe("disconnect and mode switch while the drone may be airborne (part 1)", () => {
  it("are refused in sdk while mayBeAirborne", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.fake.setStateEnabled(true);
    expect((await h.ctl.reset()).ok).toBe(true);
    await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    expect(h.ctl.snapshot().basePhase).toBe("sdk");
    expect(await h.ctl.disconnect()).toEqual({ ok: false, message: LAND_FIRST });
    expect(await h.ctl.setMode("real")).toEqual({ ok: false, message: LAND_FIRST });
    expect(h.closes).toBe(0);
    expect(h.ctl.snapshot().mode).toBe("pretend");
  });

  it("setMode is refused when idle with mayBeAirborne, and works again after the land", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.dropCommand = true;
    await h.ctl.reset(); // times out: idle session, flag still true
    expect(h.ctl.snapshot().basePhase).toBe("idle");
    expect(await h.ctl.setMode("real")).toEqual({ ok: false, message: LAND_FIRST });
    h.dropCommand = false;
    h.fake.setStateEnabled(true);
    expect((await h.ctl.land()).ok).toBe(true); // raw
    await vi.waitFor(() => expect(h.ctl.snapshot().mayBeAirborne).toBe(false), { timeout: 2000 });
    expect((await h.ctl.setMode("real")).ok).toBe(true);
  }, 25000);

  it("disconnect works on the ground after a land", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.fake.setStateEnabled(true);
    expect((await h.ctl.reset()).ok).toBe(true);
    await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    expect((await h.ctl.land()).ok).toBe(true);
    await vi.waitFor(() => expect(h.ctl.snapshot().mayBeAirborne).toBe(false), { timeout: 1000 });
    expect((await h.ctl.disconnect()).ok).toBe(true);
  });
});

describe("disconnect and mode switch while the drone may be airborne (part 2)", () => {
  it("the view model disables Disconnect and the mode switch while mayBeAirborne", () => {
    const base = {
      phase: "sdk",
      basePhase: "sdk",
      link: "ok",
      battery: null,
      heightCm: null,
      log: [],
      droneIp: "x",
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
      hold: { state: "off", reason: null },
      home: { state: "off", reason: null, targetDs: null },
    };
    const vm = (o: Record<string, unknown>) => viewModel({ ...base, ...o } as unknown as Snapshot);
    expect(vm({ mayBeAirborne: true }).disconnectEnabled).toBe(false);
    expect(vm({ mayBeAirborne: false }).disconnectEnabled).toBe(true);
    const idle = { phase: "idle", basePhase: "idle" };
    expect(vm({ ...idle, mayBeAirborne: true }).modeEnabled).toBe(false);
    expect(vm({ ...idle, mayBeAirborne: false }).modeEnabled).toBe(true);
  });
});

describe("closeSafely uses mayBeAirborne", () => {
  it("lost link, flying: sends land through the session, then closes", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    expect(h.ctl.isAirborne()).toBe(true);
    await h.ctl.closeSafely(400);
    expect(count(h, "land")).toBe(1);
    expect(h.closes).toBe(1);
  });

  it("session idle after a failed reconnect: sends land raw on the kept transport, then closes", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.dropCommand = true;
    await h.ctl.reset(); // times out
    expect(h.ctl.snapshot().basePhase).toBe("idle");
    expect(h.ctl.isAirborne()).toBe(true);
    await h.ctl.closeSafely(300);
    expect(count(h, "land")).toBe(1);
    expect(h.closes).toBe(1);
  }, 25000);

  it("no session at all: sends land raw, then closes", async () => {
    const h = await harness();
    await flyThenLoseLink(h);
    h.fake.setStateEnabled(true);
    let closing: Promise<void> | undefined;
    h.onSnap = (s) => {
      if (!closing && s.basePhase === "idle" && s.log[0]?.text === "Reset") closing = h.ctl.closeSafely(300);
    };
    await h.ctl.reset();
    expect(closing).toBeDefined();
    await closing;
    expect(count(h, "land")).toBe(1);
    expect(h.closes).toBe(1);
  });
});
