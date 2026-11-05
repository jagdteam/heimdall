import { afterEach, describe, expect, it, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type Snapshot } from "../src/main/controller";

const STATE_PORT = 18991;

describe("FlightController against fake-tello", () => {
  let fake: FakeTello;
  let ctl: FlightController;
  let last: Snapshot | undefined;

  const realTransport = () =>
    createNodeUdpTransport({
      droneIp: "127.0.0.1",
      commandPort: fake.port,
      statePort: STATE_PORT,
      bindAddress: "127.0.0.1",
    });

  async function setup(createTransport: () => ReturnType<typeof createNodeUdpTransport> = realTransport) {
    fake = await startFakeTello({
      host: "127.0.0.1",
      commandPort: 0,
      stateTargetPort: STATE_PORT,
      takeoffDelayMs: 100,
      landDelayMs: 100,
      moveDelayMs: 100,
    });
    ctl = new FlightController(
      {
        droneIp: "127.0.0.1",
        createTransport,
        session: { commandPort: fake.port, statePort: STATE_PORT, link: { degradedMs: 150, lostMs: 300 } },
      },
      (s) => {
        last = s;
      },
    );
  }
  async function connected() {
    expect((await ctl.connect()).ok).toBe(true);
    await vi.waitFor(() => expect(ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
  }

  afterEach(async () => {
    await ctl.close();
    await fake.close();
    last = undefined;
  });

  it("connects and reports battery", async () => {
    await setup();
    await connected();
    await vi.waitFor(() => expect(ctl.snapshot().battery).toBe(87), { timeout: 1000 });
    expect(ctl.snapshot().basePhase).toBe("sdk");
    expect(last?.battery).toBe(87);
    expect(last?.droneIp).toBe("127.0.0.1");
  });

  it("takes off and lands", async () => {
    await setup();
    await connected();
    expect((await ctl.takeoff()).ok).toBe(true);
    expect(ctl.snapshot().basePhase).toBe("flying");
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
    expect((await ctl.land()).ok).toBe(true);
    expect(ctl.snapshot().basePhase).toBe("sdk");
  });

  it("emergency while flying returns to sdk", async () => {
    await setup();
    await connected();
    await ctl.takeoff();
    expect((await ctl.emergency()).ok).toBe(true);
    expect(ctl.snapshot().basePhase).toBe("sdk");
    expect(fake.received).toContain("emergency");
  });

  it("logs a transport failure and lets a later connect succeed", async () => {
    let calls = 0;
    await setup(() => {
      calls++;
      return calls === 1 ? Promise.reject(new Error("port busy")) : realTransport();
    });
    const r = await ctl.connect();
    expect(r).toEqual({ ok: false, reason: "send-failed", reply: "port busy" });
    expect(ctl.snapshot().log[0]).toBe("Connection failed: port busy");
    expect(ctl.snapshot().basePhase).toBe("idle");
    expect((await ctl.connect()).ok).toBe(true);
    expect(ctl.snapshot().basePhase).toBe("sdk");
  });

  it("logs Sent/Drone lines, newest first, capped at 5", async () => {
    await setup();
    await connected();
    expect(ctl.snapshot().log.slice(0, 2)).toEqual(["Drone: ok", "Sent: command"]);
    await ctl.takeoff();
    await ctl.land();
    await ctl.takeoff();
    const log = ctl.snapshot().log;
    expect(log).toHaveLength(5);
    expect(log.slice(0, 4)).toEqual(["Drone: ok", "Sent: takeoff", "Drone: ok", "Sent: land"]);
  });
});
