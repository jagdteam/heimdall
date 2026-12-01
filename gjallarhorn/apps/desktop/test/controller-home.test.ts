/// <reference types="node" />
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController } from "../src/main/controller";
import { FlightRecorder } from "../src/main/flight-recorder";
import type { TrackerMessage, TrackerSource } from "../src/main/tracker-types";

const STATE_PORT = 18957;

/** A stand-in for the tracker listener: tests choose when it is available and push messages by hand. */
class FakeTracker implements TrackerSource {
  available = true;
  reason: string | null = null;
  private handlers: Array<(m: TrackerMessage) => void> = [];
  private seq = 0;
  onMessage(h: (m: TrackerMessage) => void): () => void {
    this.handlers.push(h);
    return () => {
      this.handlers = this.handlers.filter((x) => x !== h);
    };
  }
  /** Send one accepted message, stamped now. */
  send(o: Partial<TrackerMessage> = {}): void {
    const m: TrackerMessage = { seq: ++this.seq, ts: Date.now(), dx: 0, dy: 0, ds: 1, ok: true, ...o };
    for (const h of this.handlers) h(m);
  }
}

let fake: FakeTello | undefined;
let ctl: FlightController;
let dir: string;
let tracker: FakeTracker;
let beacon: FakeTracker;
let rcSent: string[];

beforeEach(async () => {
  dir = mkdtempSync(join(tmpdir(), "gj-ctl-home-"));
  rcSent = [];
  tracker = new FakeTracker();
  beacon = new FakeTracker();
  fake = await startFakeTello({ host: "127.0.0.1", commandPort: 0, stateSendPort: STATE_PORT, takeoffDelayMs: 50, landDelayMs: 50 });
  const f = fake;
  const endpoint = { droneIp: "127.0.0.1", commandPort: f.port, localCommandPort: 0, statePort: STATE_PORT };
  ctl = new FlightController(
    {
      endpoints: { pretend: { mode: "pretend", ...endpoint }, real: { mode: "real", ...endpoint } },
      initialMode: "pretend",
      recorder: new FlightRecorder({ dir }),
      tracker,
      beacon,
      session: { link: { degradedMs: 300, lostMs: 700 } },
      createTransport: async (t) => {
        const inner = await createNodeUdpTransport({
          droneIp: "127.0.0.1",
          commandPort: t.commandPort,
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
    },
    () => {},
  );
});

afterEach(async () => {
  await ctl.close();
  await fake?.close();
  rmSync(dir, { recursive: true, force: true });
});

/** Connect and take off, and wait for a fresh state packet. */
async function fly(): Promise<void> {
  expect((await ctl.connect()).ok).toBe(true);
  await vi.waitFor(() => expect(ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
  expect((await ctl.takeoff()).ok).toBe(true);
  await vi.waitFor(() => expect(ctl.snapshot().basePhase).toBe("flying"), { timeout: 2000 });
}

/** The flight log's home events, as [on, why]. */
function homeEvents(): Array<[boolean, string]> {
  const path = ctl.snapshot().logPath!;
  return readFileSync(path, "utf8")
    .trim()
    .split("\n")
    .map((l) => JSON.parse(l) as { type: string; on?: boolean; why?: string })
    .filter((e) => e.type === "home")
    .map((e) => [e.on as boolean, e.why as string]);
}

const homeState = () => ctl.snapshot().home.state;
const holdState = () => ctl.snapshot().hold.state;

describe("Home mode (HMDL-93)", () => {
  it("is refused on the ground", async () => {
    await ctl.connect();
    expect(ctl.home("button")).toEqual({ ok: false, message: "Home works only while flying" });
    expect(homeState()).toBe("unavailable");
  });

  it("is refused while flying with the beacon finder unavailable, naming why", async () => {
    await fly();
    beacon.available = false;
    beacon.reason = "HEIMDALL_TRACKER_KEY is not set";
    expect(ctl.home("key")).toEqual({ ok: false, message: "Beacon finder unavailable: HEIMDALL_TRACKER_KEY is not set" });
  });

  it("looks first, then search turns as rc yaw 20; a second press turns it off", async () => {
    await fly();
    expect(ctl.home("button")).toEqual({ ok: true });
    expect(homeState()).toBe("search-look"); // looks before turning: the board may already be in view
    await vi.waitFor(() => expect(rcSent).toContain("rc 0 0 0 20"), { timeout: 3000 });
    for (const t of rcSent) {
      const n = t.split(" ").slice(1).map(Number);
      expect(Math.max(...n.map(Math.abs))).toBeLessThanOrEqual(20);
    }
    expect(ctl.home("button")).toEqual({ ok: true });
    expect(homeState()).toBe("off");
    expect(homeEvents()).toEqual([[true, "button"], [false, "button"]]);
  });

  it("Home on turns Hold off, and Hold on turns Home off", async () => {
    await fly();
    expect(ctl.hold("button").ok).toBe(true);
    expect(ctl.home("button").ok).toBe(true);
    expect(holdState()).toBe("off");
    expect(ctl.hold("button").ok).toBe(true);
    expect(homeState()).toBe("off");
    expect(homeEvents()).toEqual([[true, "button"], [false, "hold"]]);
  });

  it("any stick touch cancels Home", async () => {
    await fly();
    ctl.home("button");
    ctl.setSticks({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    expect(homeState()).not.toBe("off");
    ctl.setSticks({ lr: 0, fb: 0, ud: 0, yaw: -1 });
    expect(homeState()).toBe("off");
    expect(homeEvents()).toEqual([[true, "button"], [false, "stick"]]);
  });

  it("the window blurring turns Home off", async () => {
    await fly();
    ctl.home("button");
    expect(ctl.releaseHold("blur")).toEqual({ ok: true });
    expect(homeState()).toBe("off");
    expect(homeEvents()).toEqual([[true, "button"], [false, "blur"]]);
  });

  it("emergency turns Home off", async () => {
    await fly();
    ctl.home("button");
    await ctl.emergency();
    expect(homeState()).not.toBe("search-turn");
    expect(homeEvents()).toEqual([[true, "button"], [false, "emergency"]]);
  });

  it("Set home needs a fresh beacon with both LEDs, then shows its gap", async () => {
    await fly();
    expect(ctl.setHome().ok).toBe(false);
    beacon.send({ ds: 1 });
    expect(ctl.setHome().ok).toBe(false);
    beacon.send({ ds: 48.4 });
    expect(ctl.setHome()).toEqual({ ok: true });
    expect(ctl.snapshot().home.targetDs).toBe(48.4);
  });
});
