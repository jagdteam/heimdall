import { afterEach, describe, expect, it, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { FlightController, type DroneEndpoint } from "../src/main/controller";

const STATE_PORT = 18984;

let fake: FakeTello;

let ctl: FlightController;

/** Wrap a transport; with forge on, "downvision 1" is answered "ok" locally and never sent on. */
function forgeOkTransport(inner: UdpTransport, forge: boolean): UdpTransport {
  const handlers = new Map<number, Array<(d: Uint8Array) => void>>();
  return {
    send: async (port, data) => {
      if (forge && Buffer.from(data).toString("ascii") === "downvision 1") {
        setTimeout(() => {
          for (const h of handlers.get(port) ?? []) h(Buffer.from("ok", "ascii"));
        }, 5);
        return;
      }
      await inner.send(port, data);
    },
    onMessage: (port, h) => {
      handlers.set(port, [...(handlers.get(port) ?? []), h]);
      return inner.onMessage(port, h);
    },
    close: () => inner.close(),
  };
}

/** forgeDownvisionOk: answer "downvision 1" with "ok" locally and never send it to the fake. */
async function setup(forgeDownvisionOk = false) {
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
      createTransport: async (): Promise<UdpTransport> => {
        const inner = await createNodeUdpTransport({
          droneIp: "127.0.0.1",
          commandPort: fake.port,
          localCommandPort: 0,
          statePort: STATE_PORT,
          bindAddress: "127.0.0.1",
        });
        return forgeOkTransport(inner, forgeDownvisionOk);
      },
      session: { link: { degradedMs: 1000, lostMs: 2000 } },
    },
    () => {},
  );
  expect((await ctl.connect()).ok).toBe(true);
  await vi.waitFor(() => expect(ctl.snapshot().heightCm).toBe(0), { timeout: 1000 });
}

afterEach(async () => {
  await ctl.close();
  await fake.close();
});

describe("FlightController.probe (part 1)", () => {
  it("on the ground sends sdk?, wifi?, downvision 1 and no restore when the reply was an error", async () => {
    await setup();
    const r = await ctl.probe();
    expect(r).toEqual({
      ok: true,
      results: [
        { command: "sdk?", reply: "0" },
        { command: "wifi?", reply: "0" },
        { command: "downvision 1", reply: "error" },
      ],
    });
    expect(fake.received.slice(-3)).toEqual(["sdk?", "wifi?", "downvision 1"]);
    expect(fake.received).not.toContain("downvision 0");
    const log = ctl.snapshot().log.map((l) => l.text);
    expect(log).toContain("Probe sdk?: 0");
    expect(log).toContain("Probe downvision 1: error");
  });

  it("restores the front camera when downvision 1 replied ok", async () => {
    await setup(true);
    const r = await ctl.probe();
    expect(r.ok).toBe(true);
    if (r.ok) expect(r.results.map((x) => x.command)).toEqual(["sdk?", "wifi?", "downvision 1", "downvision 0"]);
    expect(fake.received).toContain("downvision 0");
    expect(fake.received).not.toContain("downvision 1");
  });

  it("is refused while flying", async () => {
    await setup();
    expect((await ctl.takeoff()).ok).toBe(true);
    const before = fake.received.length;
    expect(await ctl.probe()).toEqual({ ok: false, message: "Only on the ground" });
    expect(fake.received.length).toBe(before);
  });
});

describe("FlightController.probe (part 2)", () => {
  it("is refused without a session", async () => {
    fake = { close: async () => {} } as unknown as FakeTello;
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
    expect(await ctl.probe()).toEqual({ ok: false, message: "Only on the ground" });
  });
});
