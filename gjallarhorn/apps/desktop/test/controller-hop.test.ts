import { afterEach, describe, expect, it, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type DroneEndpoint } from "../src/main/controller";

const STATE_PORT = 18998;
const LAND_WARNING =
  "Land requested: the drone will land as soon as its takeoff finishes. Hold Emergency to stop the motors now.";

let fake: FakeTello;

let ctl: FlightController;

async function setup() {
  fake = await startFakeTello({
    emergencyReply: true,
    host: "127.0.0.1",
    commandPort: 0,
    stateSendPort: STATE_PORT,
    takeoffDelayMs: 150,
    landDelayMs: 50,
    moveDelayMs: 50,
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
      createTransport: () =>
        createNodeUdpTransport({
          droneIp: "127.0.0.1",
          commandPort: fake.port,
          localCommandPort: 0,
          statePort: STATE_PORT,
          bindAddress: "127.0.0.1",
        }),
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

const count = (cmd: string) => fake.received.filter((c) => c === cmd).length;

describe("FlightController hop test, takeoff-land warning and pending (part 1)", () => {
  it("hop sends takeoff then land and ends in sdk", async () => {
    await setup();
    const r = await ctl.hop();
    expect(r.ok).toBe(true);
    const cmds = fake.received.filter((c) => c === "takeoff" || c === "land");
    expect(cmds).toEqual(["takeoff", "land"]);
    expect(ctl.snapshot().basePhase).toBe("sdk");
    expect(ctl.snapshot().log.map((l) => l.text)).toContain("Hop test: take off, then land as soon as the drone is ready");
  });

  it("hop is refused when takeoff would not be allowed", async () => {
    await setup();
    expect((await ctl.takeoff()).ok).toBe(true);
    const r = await ctl.hop();
    expect(r.ok).toBe(false);
    expect(count("takeoff")).toBe(1);
  });

  it("a manual land during the hop's takeoff does not produce a second land", async () => {
    await setup();
    const hop = ctl.hop();
    await vi.waitFor(() => expect(ctl.snapshot().basePhase).toBe("takingoff"), { timeout: 1000 });
    const land = ctl.land();
    await Promise.all([hop, land]);
    expect(count("land")).toBe(1);
    expect(ctl.snapshot().basePhase).toBe("sdk");
  });

  it("an emergency during the hop's takeoff does not produce a land", async () => {
    await setup();
    const hop = ctl.hop();
    await vi.waitFor(() => expect(ctl.snapshot().basePhase).toBe("takingoff"), { timeout: 1000 });
    await ctl.emergency();
    await hop;
    expect(count("land")).toBe(0);
  });
});

describe("FlightController hop test, takeoff-land warning and pending (part 2)", () => {
  it("land while taking off shows the warning until the land result arrives", async () => {
    await setup();
    const takeoff = ctl.takeoff();
    await vi.waitFor(() => expect(ctl.snapshot().basePhase).toBe("takingoff"), { timeout: 1000 });
    const land = ctl.land();
    expect(ctl.snapshot().hint).toBe(LAND_WARNING);
    await takeoff;
    expect(ctl.snapshot().hint).toBe(LAND_WARNING);
    await land;
    expect(ctl.snapshot().hint).toBeNull();
  });

  it("land during takeoff reaches the fake only after the takeoff ok, and ends in sdk", async () => {
    await setup();
    const takeoff = ctl.takeoff();
    await vi.waitFor(() => expect(ctl.snapshot().basePhase).toBe("takingoff"), { timeout: 1000 });
    const land = ctl.land();
    expect(ctl.snapshot().landPending).toBe(true);
    await new Promise((r) => setTimeout(r, 80));
    expect(count("land")).toBe(0);
    expect((await takeoff).ok).toBe(true);
    expect((await land).ok).toBe(true);
    expect(fake.received.filter((c) => c === "takeoff" || c === "land")).toEqual(["takeoff", "land"]);
    expect(ctl.snapshot().basePhase).toBe("sdk");
    expect(ctl.snapshot().landPending).toBe(false);
    expect(ctl.snapshot().landSentAtMs).toBeNull();
  });

  it("land on the ground or in flight shows no warning", async () => {
    await setup();
    await ctl.takeoff();
    const land = ctl.land();
    expect(ctl.snapshot().hint).toBeNull();
    await land;
  });
});

describe("FlightController hop test, takeoff-land warning and pending (part 3)", () => {
  it("pending is set while an action waits and cleared when its result arrives", async () => {
    await setup();
    expect(ctl.snapshot().pending).toBeNull();
    const before = Date.now();
    const p = ctl.takeoff();
    const pending = ctl.snapshot().pending;
    expect(pending?.command).toBe("takeoff");
    expect(pending?.sinceMs).toBeGreaterThanOrEqual(before);
    await p;
    expect(ctl.snapshot().pending).toBeNull();
  });

  it("pending covers connect", async () => {
    const seen: Array<string | undefined> = [];
    fake = await startFakeTello({ host: "127.0.0.1", commandPort: 0, stateSendPort: STATE_PORT });
    ctl = new FlightController(
      {
        endpoints: {
          pretend: { mode: "pretend", droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
          real: { mode: "real", droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
        },
        initialMode: "pretend",
        createTransport: () =>
          createNodeUdpTransport({
            droneIp: "127.0.0.1",
            commandPort: fake.port,
            localCommandPort: 0,
            statePort: STATE_PORT,
            bindAddress: "127.0.0.1",
          }),
      },
      (snap) => {
        seen.push(snap.pending?.command);
      },
    );
    await ctl.connect();
    expect(seen).toContain("command");
    expect(ctl.snapshot().pending).toBeNull();
  });
});
