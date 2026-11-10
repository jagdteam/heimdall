import { afterEach, describe, expect, it, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { FlightController, type DroneEndpoint, type Snapshot } from "../src/main/controller";

const STATE_PORT = 18991;

describe("FlightController against fake-tello", () => {
  let fake: FakeTello;
  let ctl: FlightController;
  let last: Snapshot | undefined;

  const realTransport = (t?: DroneEndpoint) =>
    createNodeUdpTransport({
      droneIp: "127.0.0.1",
      commandPort: t?.commandPort ?? fake.port,
      statePort: STATE_PORT,
      bindAddress: "127.0.0.1",
    });

  async function setup(
    createTransport: (t: DroneEndpoint) => Promise<UdpTransport> = realTransport,
    initialMode: "pretend" | "real" = "pretend",
  ) {
    fake = await startFakeTello({
      host: "127.0.0.1",
      commandPort: 0,
      stateSendPort: STATE_PORT,
      takeoffDelayMs: 100,
      landDelayMs: 100,
      moveDelayMs: 100,
    });
    ctl = new FlightController(
      {
        endpoints: {
          pretend: { mode: "pretend", droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
          real: { mode: "real", droneIp: "10.9.8.7", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
        },
        initialMode,
        createTransport,
        session: { link: { degradedMs: 150, lostMs: 300 } },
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
    expect(ctl.snapshot().log[0]).toEqual(expect.objectContaining({ text: "Connection failed: port busy" }));
    expect(ctl.snapshot().basePhase).toBe("idle");
    expect((await ctl.connect()).ok).toBe(true);
    expect(ctl.snapshot().basePhase).toBe("sdk");
  });

  it("logs plain-word lines with a time, newest first, capped at 8", async () => {
    await setup();
    await connected();
    const first = ctl.snapshot().log.slice(0, 2);
    expect(first.map((e) => e.text)).toEqual(["Drone said ok", "Connect"]);
    expect(first[0]?.time).toMatch(/^\d\d:\d\d:\d\d$/);
    await ctl.takeoff();
    await ctl.land();
    await ctl.takeoff();
    await ctl.land();
    const log2 = ctl.snapshot().log;
    expect(log2).toHaveLength(8);
    expect(log2.slice(0, 4).map((e) => e.text)).toEqual(["Drone said ok", "Land", "Drone said ok", "Take off"]);
  });

  it("starts in the initial mode with its drone IP and a default wifi status", async () => {
    await setup(realTransport, "real");
    const s = ctl.snapshot();
    expect(s.mode).toBe("real");
    expect(s.droneIp).toBe("10.9.8.7");
    expect(s.wifi).toEqual({ supported: false, connected: false, ssid: null, onTello: false, signalPct: null });
    expect(s.hint).toBeNull();
  });

  it("setWifi updates the snapshot", async () => {
    await setup();
    const w = { supported: true, connected: true, ssid: "TELLO-ABC", onTello: true, signalPct: null };
    ctl.setWifi(w);
    expect(ctl.snapshot().wifi).toEqual(w);
    expect(last?.wifi).toEqual(w);
  });

  it("switches mode while idle and logs it", async () => {
    await setup();
    expect(await ctl.setMode("real")).toEqual({ ok: true });
    expect(ctl.snapshot().mode).toBe("real");
    expect(ctl.snapshot().droneIp).toBe("10.9.8.7");
    expect(ctl.snapshot().log[0]?.text).toBe("Switched to real drone");
    await ctl.setMode("pretend");
    expect(ctl.snapshot().log[0]?.text).toBe("Switched to pretend drone");
  });

  it("refuses a mode switch while connected, allows it after disconnect", async () => {
    await setup();
    await connected();
    expect(await ctl.setMode("real")).toEqual({ ok: false, message: "Land and disconnect first" });
    expect(ctl.snapshot().mode).toBe("pretend");
    expect(await ctl.disconnect()).toEqual({ ok: true });
    expect(ctl.snapshot().basePhase).toBe("idle");
    expect(ctl.snapshot().log[0]?.text).toBe("Disconnected");
    expect((await ctl.setMode("real")).ok).toBe(true);
  });

  it("disconnect only works on the ground, and a fresh connect works after it", async () => {
    await setup();
    expect(await ctl.disconnect()).toEqual({ ok: false, message: "Only on the ground" });
    await connected();
    await ctl.takeoff();
    expect(await ctl.disconnect()).toEqual({ ok: false, message: "Only on the ground" });
    await ctl.land();
    await vi.waitFor(() => expect(ctl.snapshot().mayBeAirborne).toBe(false), { timeout: 1000 });
    expect((await ctl.disconnect()).ok).toBe(true);
    await connected();
    expect(ctl.snapshot().basePhase).toBe("sdk");
  });

  it("uses the endpoint of the new mode for the next connect", async () => {
    const seen: string[] = [];
    await setup((t) => {
      seen.push(`${t.mode}@${t.droneIp}`);
      return realTransport(t);
    });
    await ctl.setMode("real");
    await ctl.connect();
    expect(seen).toEqual(["real@10.9.8.7"]);
  });

  it("reports a rejected command as a failed result", async () => {
    await setup();
    await connected();
    const r = await ctl.takeoff();
    expect(r.ok).toBe(true);
    const r2 = await ctl.takeoff(); // not valid while flying
    expect(r2.ok).toBe(false);
  });
});

describe("FlightController timeout hint", () => {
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
