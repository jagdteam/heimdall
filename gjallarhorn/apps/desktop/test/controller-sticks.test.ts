import { afterEach, describe, expect, it, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type DroneEndpoint } from "../src/main/controller";

const STATE_PORT = 18985;

describe("FlightController.setSticks", () => {
  let fake: FakeTello;
  let ctl: FlightController;
  let rcSent: string[];

  async function setup() {
    rcSent = [];
    fake = await startFakeTello({
      host: "127.0.0.1",
      commandPort: 0,
      stateSendPort: STATE_PORT,
      takeoffDelayMs: 50,
      landDelayMs: 50,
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
          return {
            send: (port, data) => {
              const text = Buffer.from(data).toString("ascii");
              if (text.startsWith("rc ")) rcSent.push(text);
              return inner.send(port, data);
            },
            onMessage: (port, h) => inner.onMessage(port, h),
            close: () => inner.close(),
          };
        },
        session: { link: { degradedMs: 1000, lostMs: 2000 } },
      },
      () => {},
    );
    expect((await ctl.connect()).ok).toBe(true);
    await vi.waitFor(() => expect(ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
  }

  afterEach(async () => {
    await ctl.close();
    await fake.close();
  });

  it("forwards sticks to the session so rc frames carry them", async () => {
    await setup();
    expect((await ctl.takeoff()).ok).toBe(true);
    ctl.setSticks({ lr: 0, fb: 30, ud: 0, yaw: 0 });
    await vi.waitFor(() => expect(rcSent).toContain("rc 0 30 0 0"), { timeout: 1000 });
  });

  it("clamps and rounds", async () => {
    await setup();
    await ctl.takeoff();
    ctl.setSticks({ lr: 250, fb: -250, ud: 10.6, yaw: -0.4 });
    await vi.waitFor(() => expect(rcSent).toContain("rc 100 -100 11 0"), { timeout: 1000 });
  });

  it("ignores invalid input", async () => {
    await setup();
    await ctl.takeoff();
    const bad: unknown[] = [
      null,
      undefined,
      "x",
      { lr: 1, fb: 2, ud: 3 },
      { lr: 1, fb: 2, ud: 3, yaw: "4" },
      { lr: NaN, fb: 0, ud: 0, yaw: 0 },
      { lr: Infinity, fb: 0, ud: 0, yaw: 0 },
    ];
    for (const b of bad) ctl.setSticks(b as never);
    await new Promise((r) => setTimeout(r, 200));
    expect(rcSent.every((t) => t === "rc 0 0 0 0")).toBe(true);
  });

  it("does nothing without a session", () => {
    rcSent = [];
    ctl = new FlightController(
      {
        endpoints: {
          pretend: { mode: "pretend", droneIp: "127.0.0.1", commandPort: 1, localCommandPort: 0, statePort: STATE_PORT },
          real: { mode: "real", droneIp: "127.0.0.1", commandPort: 1, localCommandPort: 0, statePort: STATE_PORT },
        },
        initialMode: "pretend",
        createTransport: () => Promise.reject(new Error("unused")),
      },
      () => {},
    );
    fake = { close: async () => {} } as unknown as FakeTello;
    expect(() => ctl.setSticks({ lr: 1, fb: 1, ud: 1, yaw: 1 })).not.toThrow();
  });
});
