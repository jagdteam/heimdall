import { afterEach, describe, expect, it, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { FlightController, type DroneMode, type DroneEndpoint } from "../src/main/controller";

const STATE_PORT = 18993;

let fake: FakeTello;

let ctl: FlightController;

async function setup(mode: DroneMode = "pretend", noStateHintMs = 200) {
  fake = await startFakeTello({
    emergencyReply: true,
    host: "127.0.0.1",
    commandPort: 0,
    stateSendPort: STATE_PORT,
    takeoffDelayMs: 50,
    landDelayMs: 100,
    moveDelayMs: 50,
  });
  const endpoint = (m: DroneMode): DroneEndpoint => ({
    mode: m,
    droneIp: "127.0.0.1",
    commandPort: fake.port,
    localCommandPort: 0,
    statePort: STATE_PORT,
  });
  ctl = new FlightController(
    {
      endpoints: { pretend: endpoint("pretend"), real: endpoint("real") },
      initialMode: mode,
      createTransport: () =>
        createNodeUdpTransport({
          droneIp: "127.0.0.1",
          commandPort: fake.port,
          statePort: STATE_PORT,
          bindAddress: "127.0.0.1",
        }),
      noStateHintMs,
    },
    () => {},
  );
}

afterEach(async () => {
  await ctl.close();
  await fake.close();
});

describe("FlightController landing before close and telemetry hint (part 1)", () => {
  it("isAirborne is false idle and on the ground, true in flight", async () => {
    await setup();
    expect(ctl.isAirborne()).toBe(false);
    await ctl.connect();
    await vi.waitFor(() => expect(ctl.snapshot().battery).toBe(87), { timeout: 1000 });
    expect(ctl.isAirborne()).toBe(false);
    await ctl.takeoff();
    expect(ctl.isAirborne()).toBe(true);
  });

  it("isAirborne is true in sdk phase when the last known height is above 0", async () => {
    await setup();
    await ctl.connect();
    await vi.waitFor(() => expect(ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
    await ctl.takeoff();
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    // emergency drops the phase to sdk while the last known height is still 80
    fake.setStateEnabled(false);
    await ctl.emergency();
    expect(ctl.snapshot().basePhase).toBe("sdk");
    expect(ctl.snapshot().heightCm).toBe(80);
    expect(ctl.isAirborne()).toBe(true);
  });

  it("closeSafely on the ground resolves at once without sending land", async () => {
    await setup();
    await ctl.connect();
    await vi.waitFor(() => expect(ctl.snapshot().battery).toBe(87), { timeout: 1000 });
    await ctl.closeSafely();
    expect(fake.received).not.toContain("land");
  });
});

describe("FlightController landing before close and telemetry hint (part 2)", () => {
  it("closeSafely in flight logs, sends land, waits for the ground, then closes", async () => {
    await setup();
    await ctl.connect();
    await vi.waitFor(() => expect(ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
    await ctl.takeoff();
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    const seen: string[] = [];
    const poll = setInterval(() => seen.push(...ctl.snapshot().log.map((l) => l.text)), 10);
    await ctl.closeSafely();
    clearInterval(poll);
    expect(seen).toContain("Landing before closing");
    expect(fake.received).toContain("land");
    expect(ctl.snapshot().heightCm).toBe(0);
    expect(ctl.isAirborne()).toBe(false);
  });

  it("closeSafely gives up after the timeout when the drone never reports the ground", async () => {
    await setup();
    await ctl.connect();
    await vi.waitFor(() => expect(ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
    await ctl.takeoff();
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    fake.setStateEnabled(false); // the controller keeps seeing height 80
    const t0 = Date.now();
    await ctl.closeSafely(400);
    const took = Date.now() - t0;
    expect(took).toBeGreaterThanOrEqual(350);
    expect(took).toBeLessThan(3000);
  });
});

describe("FlightController landing before close and telemetry hint (part 3)", () => {
  it("sets the no-telemetry hint in real mode and clears it when state arrives", async () => {
    await setup("real");
    fake.setStateEnabled(false);
    await ctl.connect();
    await vi.waitFor(
      () =>
        expect(ctl.snapshot().hint).toBe(
          "Connected, but no status messages from the drone. Check Windows Firewall allows Gjallarhorn on Public networks.",
        ),
      { timeout: 2000 },
    );
    fake.setStateEnabled(true);
    await vi.waitFor(() => expect(ctl.snapshot().hint).toBeNull(), { timeout: 2000 });
  });

  it("uses the pretend wording in pretend mode", async () => {
    await setup("pretend");
    fake.setStateEnabled(false);
    await ctl.connect();
    await vi.waitFor(
      () =>
        expect(ctl.snapshot().hint).toBe(
          "Connected, but the pretend drone sends no status. Is fake-tello on the right ports?",
        ),
      { timeout: 2000 },
    );
  });

  it("does not set the hint when state arrives in time", async () => {
    await setup("real", 400);
    await ctl.connect();
    await new Promise((r) => setTimeout(r, 600));
    expect(ctl.snapshot().hint).toBeNull();
  });
});
