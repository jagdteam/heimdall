import { describe, it, expect, afterEach, vi } from "vitest";
import { TelloSession, type Phase } from "@gjallarhorn/tello-core";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "../src/index";

const STATE_PORT = 18990;

let fake: FakeTello;

let session: TelloSession;

async function setup() {
  fake = await startFakeTello({
    host: "127.0.0.1",
    commandPort: 0,
    stateSendPort: STATE_PORT,
    takeoffDelayMs: 100,
    landDelayMs: 100,
    moveDelayMs: 50,
  });
  const transport = await createNodeUdpTransport({
    droneIp: "127.0.0.1",
    commandPort: fake.port,
    statePort: STATE_PORT,
    bindAddress: "127.0.0.1",
  });
  session = new TelloSession(transport, { commandPort: fake.port, statePort: STATE_PORT, link: { degradedMs: 150, lostMs: 300 } });
}

/** Connect, then wait for the first state packet: takeoff is refused while the link is "lost". */
async function connected() {
  await session.connect();
  await vi.waitFor(() => expect(session.link).toBe("ok"), { timeout: 1000 });
}

afterEach(async () => {
  await session.close();
  await fake.close();
});

describe("TelloSession over real UDP against fake-tello (part 1)", () => {
  it("connects, receives state, link ok", async () => {
    await setup();
    const states: number[] = [];
    session.on("state", (s) => s.bat !== undefined && states.push(s.bat));
    const r = await session.connect();
    expect(r.ok).toBe(true);
    expect(session.basePhase).toBe("sdk");
    await vi.waitFor(() => expect(states).toContain(87), { timeout: 1000 });
    await vi.waitFor(() => expect(session.link).toBe("ok"), { timeout: 1000 });
  });

  it("takes off, streams rc, lands", async () => {
    await setup();
    await connected();
    expect((await session.takeoff()).ok).toBe(true);
    expect(session.phase).toBe("flying");
    await vi.waitFor(() => expect(fake.rcCount).toBeGreaterThan(0), { timeout: 1000 });
    const n = fake.rcCount;
    await vi.waitFor(() => expect(fake.rcCount).toBeGreaterThan(n), { timeout: 1000 });
    expect((await session.land()).ok).toBe(true);
    expect(session.phase).toBe("sdk");
    expect(fake.flying).toBe(false);
  });

  it("emergency lands the fake and returns to sdk", async () => {
    await setup();
    await connected();
    await session.takeoff();
    await session.emergency();
    expect(fake.received).toContain("emergency");
    expect(session.phase).toBe("sdk");
    expect(fake.flying).toBe(false);
  });
});

describe("TelloSession over real UDP against fake-tello (part 2)", () => {
  it("goes lost when state stops; land still goes out", async () => {
    await setup();
    await connected();
    await session.takeoff();
    const phases: Phase[] = [];
    session.on("phase", (p) => phases.push(p));
    fake.setStateEnabled(false);
    await vi.waitFor(() => expect(session.phase).toBe("lost"), { timeout: 1000 });
    void session.land();
    await vi.waitFor(() => expect(fake.received).toContain("land"), { timeout: 1000 });
  });
});
