import { describe, expect, it, vi } from "vitest";
import { startFakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type DroneEndpoint } from "../src/main/controller";


describe("FlightController stale readouts", () => {
  it("keeps the last battery and height and marks them stale while the link is lost", async () => {
    const fake = await startFakeTello({
      host: "127.0.0.1",
      commandPort: 0,
      stateSendPort: 18992,
      takeoffDelayMs: 50,
      landDelayMs: 50,
      moveDelayMs: 50,
    });
    const endpoint = (mode: "pretend" | "real"): DroneEndpoint => ({
      mode,
      droneIp: "127.0.0.1",
      commandPort: fake.port,
      localCommandPort: 0,
      statePort: 18992,
    });
    const ctl = new FlightController(
      {
        endpoints: { pretend: endpoint("pretend"), real: endpoint("real") },
        initialMode: "pretend",
        createTransport: async () =>
          createNodeUdpTransport({
            droneIp: "127.0.0.1",
            commandPort: fake.port,
            statePort: 18992,
            bindAddress: "127.0.0.1",
          }),
        session: { link: { degradedMs: 100, lostMs: 200 } },
      },
      () => {},
    );
    try {
      expect((await ctl.connect()).ok).toBe(true);
      await vi.waitFor(() => expect(ctl.snapshot().battery).toBe(87), { timeout: 1000 });
      expect(ctl.snapshot().stale).toBe(false);
      fake.setStateEnabled(false);
      await vi.waitFor(() => expect(ctl.snapshot().link).toBe("lost"), { timeout: 2000 });
      const s = ctl.snapshot();
      expect(s.stale).toBe(true);
      expect(s.battery).toBe(87);
      expect(s.heightCm).toBe(0);
    } finally {
      await ctl.close();
      await fake.close();
    }
  });
});
