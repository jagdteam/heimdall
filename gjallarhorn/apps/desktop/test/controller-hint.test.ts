import { afterEach, describe, expect, it, vi } from "vitest";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { FlightController, type DroneEndpoint } from "../src/main/controller";


afterEach(() => {
  vi.useRealTimers();
});

const silent: UdpTransport = {
  send: async () => {},
  onMessage: () => () => {},
  close: async () => {},
};

const HINT =
  "No answer from the drone. Check: laptop on the TELLO Wi-Fi? Windows Firewall allowing Gjallarhorn on Public networks?";

function make(initialMode: "pretend" | "real") {
  const endpoint = (mode: "pretend" | "real"): DroneEndpoint => ({
    mode,
    droneIp: "1.2.3.4",
    commandPort: 9,
    localCommandPort: 0,
    statePort: 10,
  });
  return new FlightController(
    {
      endpoints: { pretend: endpoint("pretend"), real: endpoint("real") },
      initialMode,
      createTransport: async () => silent,
    },
    () => {},
  );
}

describe("FlightController timeout hint", () => {
  it("sets the hint after a real-mode connect timeout, clears it on mode switch", async () => {
    vi.useFakeTimers();
    const ctl = make("real");
    const p = ctl.connect();
    await vi.advanceTimersByTimeAsync(8000);
    const r = await p;
    expect(r).toEqual({ ok: false, reason: "timeout" });
    const s = ctl.snapshot();
    expect(s.hint).toBe(HINT);
    expect(s.log[0]?.text).toBe("No answer from the drone");
    await ctl.setMode("pretend");
    expect(ctl.snapshot().hint).toBeNull();
    await ctl.close();
  });

  it("does not set the hint in pretend mode", async () => {
    vi.useFakeTimers();
    const ctl = make("pretend");
    const p = ctl.connect();
    await vi.advanceTimersByTimeAsync(8000);
    await p;
    expect(ctl.snapshot().hint).toBeNull();
    await ctl.close();
  });
});
