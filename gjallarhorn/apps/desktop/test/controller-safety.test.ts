import { afterEach, describe, expect, it, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { FlightController, type DroneMode, type DroneEndpoint } from "../src/main/controller";

const STATE_PORT = 18993;

describe("FlightController landing before close and telemetry hint", () => {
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

describe("FlightController transport errors and cancelled connects", () => {
  const endpoint = (mode: DroneMode, ip = "192.168.10.1"): DroneEndpoint => ({
    mode,
    droneIp: ip,
    commandPort: 9,
    localCommandPort: 0,
    statePort: 10,
  });

  function double() {
    let emit: (e: Error) => void = () => {};
    const t: UdpTransport & { onError(h: (e: Error) => void): () => void; closed: number } = {
      closed: 0,
      send: async () => {},
      onMessage: () => () => {},
      onError(h) {
        emit = h;
        return () => {};
      },
      close: async () => {
        t.closed++;
      },
    };
    return { t, emit: (e: Error) => emit(e) };
  }

  function make(createTransport: () => Promise<UdpTransport>, realIp = "192.168.10.1") {
    return new FlightController(
      {
        endpoints: { pretend: endpoint("pretend", "127.0.0.1"), real: endpoint("real", realIp) },
        initialMode: "real",
        createTransport,
      },
      () => {},
    );
  }

  afterEach(() => {
    vi.useRealTimers();
  });

  it("logs a transport error and hints about a busy port for EADDRINUSE", async () => {
    vi.useFakeTimers();
    const d = double();
    const ctl = make(async () => d.t);
    const p = ctl.connect();
    await vi.advanceTimersByTimeAsync(0);
    d.emit(Object.assign(new Error("bind EADDRINUSE 0.0.0.0:8890"), { code: "EADDRINUSE" }));
    const s = ctl.snapshot();
    expect(s.log[0]?.text).toBe("Network error: bind EADDRINUSE 0.0.0.0:8890");
    expect(s.hint).toBe(
      "Could not open the drone status port (bind EADDRINUSE 0.0.0.0:8890). Is another Gjallarhorn or fake-tello running?",
    );
    await vi.advanceTimersByTimeAsync(8000);
    await p;
    expect(ctl.snapshot().hint).toContain("Could not open the drone status port");
    await ctl.close();
  });

  it("uses a plain network hint for other errors", async () => {
    vi.useFakeTimers();
    const d = double();
    const ctl = make(async () => d.t);
    const p = ctl.connect();
    await vi.advanceTimersByTimeAsync(0);
    d.emit(new Error("boom"));
    expect(ctl.snapshot().hint).toBe("Network error: boom");
    expect(ctl.snapshot().log[0]?.text).toBe("Network error: boom");
    await vi.advanceTimersByTimeAsync(8000);
    await p;
    await ctl.close();
  });

  it("works with a transport that has no onError", async () => {
    vi.useFakeTimers();
    const ctl = make(async () => ({ send: async () => {}, onMessage: () => () => {}, close: async () => {} }));
    const p = ctl.connect();
    await vi.advanceTimersByTimeAsync(8000);
    await p;
    await ctl.close();
  });

  it("cancels a connect that finishes creating its transport after close", async () => {
    const d = double();
    let release: (t: UdpTransport) => void = () => {};
    const ctl = make(() => new Promise<UdpTransport>((r) => (release = r)));
    const p = ctl.connect();
    await ctl.close();
    release(d.t);
    expect(await p).toEqual({ ok: false, reason: "cancelled" });
    expect(d.t.closed).toBe(1);
    expect(ctl.snapshot().basePhase).toBe("idle");
  });

  it("flags a non-standard real drone IP", () => {
    expect(make(async () => double().t, "192.168.10.1").snapshot().nonStandardIp).toBe(false);
    expect(make(async () => double().t, "10.9.8.7").snapshot().nonStandardIp).toBe(true);
  });
});
