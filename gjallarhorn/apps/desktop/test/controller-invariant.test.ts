import { afterEach, describe, expect, it, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { FlightController, type DroneEndpoint } from "../src/main/controller";
import { viewModel } from "../src/renderer/view-model";

const STATE_PORT = 18996;
const SAMPLE_MS = 100;
const MAX_NO_LAND_MS = 4500;
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

interface Sample {
  at: number;
  airborne: boolean;
  emergency: boolean;
  landWay: boolean;
  label: string;
}

describe("airborne invariant: Emergency always, a way to land within a few seconds (real-drone busy rules)", () => {
  let fake: FakeTello;
  let ctl: FlightController;
  let timer: ReturnType<typeof setInterval> | undefined;
  const samples: Sample[] = [];
  let landsToDrop = 0;

  async function setup(dropLands: number) {
    landsToDrop = dropLands;
    fake = await startFakeTello({
      host: "127.0.0.1",
      commandPort: 0,
      stateSendPort: STATE_PORT,
      stateIntervalMs: 50,
      takeoffDelayMs: 700,
      landDelayMs: 200,
      realBusy: true,
    });
    const endpoint = (mode: "pretend" | "real"): DroneEndpoint => ({
      mode,
      droneIp: "127.0.0.1",
      commandPort: fake.port,
      localCommandPort: 0,
      statePort: STATE_PORT,
    });
    ctl = new FlightController(
      {
        endpoints: { pretend: endpoint("pretend"), real: endpoint("real") },
        initialMode: "pretend",
        createTransport: async () => {
          const inner = await createNodeUdpTransport({
            droneIp: "127.0.0.1",
            commandPort: fake.port,
            localCommandPort: 0,
            statePort: STATE_PORT,
            bindAddress: "127.0.0.1",
          });
          // The drone silently ignores the first N lands: they never reach the fake.
          const wrapped: UdpTransport = {
            send: (port, data) => {
              if (landsToDrop > 0 && Buffer.from(data).toString("ascii") === "land") {
                landsToDrop--;
                return Promise.resolve();
              }
              return inner.send(port, data);
            },
            onMessage: (port, h) => inner.onMessage(port, h),
            close: () => inner.close(),
          };
          return wrapped;
        },
        session: { link: { degradedMs: 1000, lostMs: 2000 } },
      },
      () => {},
    );
    expect((await ctl.connect()).ok).toBe(true);
    await vi.waitFor(() => expect(ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
  }

  function startSampling() {
    const t0 = Date.now();
    timer = setInterval(() => {
      const snap = ctl.snapshot();
      const vm = viewModel(snap);
      const b = snap.basePhase;
      samples.push({
        at: Date.now() - t0,
        airborne: fake.flying || b === "takingoff" || b === "flying" || b === "landing",
        emergency: vm.emergencyEnabled,
        landWay: vm.landEnabled || snap.landPending === true,
        label: vm.landLabel,
      });
    }, SAMPLE_MS);
  }

  function check() {
    const air = samples.filter((s) => s.airborne);
    expect(air.length).toBeGreaterThan(0);
    expect(air.filter((s) => !s.emergency)).toEqual([]);
    let runStart: number | null = null;
    let longest = 0;
    for (const s of samples) {
      if (s.airborne && !s.landWay) {
        runStart ??= s.at;
        longest = Math.max(longest, s.at - runStart);
      } else {
        runStart = null;
      }
    }
    expect(longest).toBeLessThanOrEqual(MAX_NO_LAND_MS);
  }

  afterEach(async () => {
    if (timer) clearInterval(timer);
    timer = undefined;
    samples.length = 0;
    await ctl.close();
    await fake.close();
  });

  it("land pressed during takeoff", async () => {
    await setup(0);
    startSampling();
    void ctl.takeoff();
    await vi.waitFor(() => expect(ctl.snapshot().basePhase).toBe("takingoff"), { timeout: 1000 });
    await wait(200);
    void ctl.land();
    await wait(MAX_NO_LAND_MS + 1000);
    check();
    expect(fake.received.filter((c) => c === "land")).toHaveLength(1);
    expect(ctl.snapshot().basePhase).toBe("sdk");
    expect(fake.flying).toBe(false);
  }, 15000);

  it("land after takeoff ok that the drone silently ignores", async () => {
    await setup(1);
    startSampling();
    expect((await ctl.takeoff()).ok).toBe(true);
    void ctl.land();
    await wait(MAX_NO_LAND_MS + 700);
    check();
    expect(samples.at(-1)?.label).toBe("Land again");
    expect(ctl.snapshot().basePhase).toBe("landing");
    expect((await ctl.retryLand()).ok).toBe(true);
    expect(ctl.snapshot().basePhase).toBe("sdk");
    expect(fake.flying).toBe(false);
  }, 15000);
});
