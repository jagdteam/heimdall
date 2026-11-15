import { afterEach, describe, expect, it, vi } from "vitest";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { FlightController, type DroneMode, type DroneEndpoint } from "../src/main/controller";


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

describe("FlightController transport errors and cancelled connects (part 1)", () => {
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
});

describe("FlightController transport errors and cancelled connects (part 2)", () => {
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
