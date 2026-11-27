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

const STATE_PORT = 18950;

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
let rcSent: string[];

beforeEach(async () => {
  dir = mkdtempSync(join(tmpdir(), "gj-ctl-hold-"));
  rcSent = [];
  tracker = new FakeTracker();
  fake = await startFakeTello({ host: "127.0.0.1", commandPort: 0, stateSendPort: STATE_PORT, takeoffDelayMs: 50, landDelayMs: 50 });
  const f = fake;
  const endpoint = { droneIp: "127.0.0.1", commandPort: f.port, localCommandPort: 0, statePort: STATE_PORT };
  ctl = new FlightController(
    {
      endpoints: { pretend: { mode: "pretend", ...endpoint }, real: { mode: "real", ...endpoint } },
      initialMode: "pretend",
      recorder: new FlightRecorder({ dir }),
      tracker,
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

/** The flight log's hold events, as [on, why]. */
function holdEvents(): Array<[boolean, string]> {
  const path = ctl.snapshot().logPath!;
  return readFileSync(path, "utf8")
    .trim()
    .split("\n")
    .map((l) => JSON.parse(l) as { type: string; on?: boolean; why?: string })
    .filter((e) => e.type === "hold")
    .map((e) => [e.on as boolean, e.why as string]);
}

const holdState = () => ctl.snapshot().hold.state;

describe("Hold rule 1: on only while flying and with the tracker available", () => {
  it("is refused on the ground, with the reason", async () => {
    await ctl.connect();
    expect(holdState()).toBe("unavailable");
    const r = ctl.hold("button");
    expect(r).toEqual({ ok: false, message: "Hold works only while flying" });
    expect(holdEvents()).toEqual([]);
  });

  it("is refused when the tracker is unavailable, naming why", async () => {
    await fly();
    tracker.available = false;
    tracker.reason = "HEIMDALL_TRACKER_KEY is not set";
    expect(ctl.snapshot().hold).toEqual({ state: "unavailable", reason: "Tracker unavailable: HEIMDALL_TRACKER_KEY is not set" });
    expect(ctl.hold("key").ok).toBe(false);
  });

  it("turns on while flying: no-camera until a message, then holding; a second press turns it off", async () => {
    await fly();
    expect(holdState()).toBe("off");
    expect(ctl.hold("pad")).toEqual({ ok: true });
    expect(holdState()).toBe("no-camera");
    tracker.send();
    expect(holdState()).toBe("holding");
    expect(ctl.hold("pad")).toEqual({ ok: true });
    expect(holdState()).toBe("off");
    expect(holdEvents()).toEqual([[true, "pad"], [false, "pad"]]);
  });

  it("is refused with no heading from the drone, and allowed with one", async () => {
    await fly();
    const inner = ctl as unknown as { latest: { yaw?: number } | null };
    const real = inner.latest;
    // set and checked in one step, so no state packet can slip in between
    inner.latest = { ...real };
    delete inner.latest.yaw;
    expect(ctl.snapshot().hold).toEqual({ state: "unavailable", reason: "No heading from the drone yet" });
    expect(ctl.hold("button")).toEqual({ ok: false, message: "No heading from the drone yet" });
    expect(holdEvents()).toEqual([]);
    inner.latest = { ...real, yaw: 12 };
    expect(ctl.hold("button")).toEqual({ ok: true });
    expect(holdState()).toBe("no-camera");
  });

  it("refuses an unknown source", async () => {
    await fly();
    expect(ctl.hold("mouse").ok).toBe(false);
    expect(holdState()).toBe("off");
  });
});

describe("Hold rule 2: nudges never exceed 20", () => {
  it("clamps a huge drift to 20 and sends it as an rc line", async () => {
    await fly();
    ctl.hold("button");
    tracker.send({ dx: 5000, ds: 3 });
    await vi.waitFor(() => expect(rcSent).toContain("rc 20 -20 0 0"), { timeout: 1000 });
    for (const t of rcSent) {
      const n = t.split(" ").slice(1).map(Number);
      expect(Math.max(...n.map(Math.abs))).toBeLessThanOrEqual(20);
    }
  });
});

describe("Hold rule 3: any stick touch cancels at once", () => {
  it("a stick of 1 on any axis cancels, and the event says stick", async () => {
    await fly();
    ctl.hold("button");
    tracker.send({ dx: 100 });
    ctl.setSticks({ lr: 0, fb: 0, ud: 0, yaw: 0 });
    expect(holdState()).toBe("holding");
    ctl.setSticks({ lr: 0, fb: -1, ud: 0, yaw: 0 });
    expect(holdState()).toBe("off");
    expect(holdEvents()).toEqual([[true, "button"], [false, "stick"]]);
    await vi.waitFor(() => expect(rcSent).toContain("rc 0 -1 0 0"), { timeout: 1000 });
  });

  it("each axis cancels at 1", async () => {
    await fly();
    for (const s of [{ lr: 1 }, { ud: -1 }, { yaw: 1 }]) {
      ctl.hold("button");
      ctl.setSticks({ lr: 0, fb: 0, ud: 0, yaw: 0, ...s });
      expect(holdState()).toBe("off");
    }
  });
});

describe("Hold off on blur or hidden (off only, never on)", () => {
  it("turns Hold off when on, with the reason in the log, and stays off when called again", async () => {
    await fly();
    ctl.hold("button");
    expect(ctl.releaseHold("blur")).toEqual({ ok: true });
    expect(holdState()).toBe("off");
    expect(ctl.releaseHold("hidden")).toEqual({ ok: true });
    expect(holdState()).toBe("off");
    expect(holdEvents()).toEqual([[true, "button"], [false, "blur"]]);
  });

  it("does not turn Hold on when it is off, even after a camera timeout turned it off", async () => {
    await fly();
    expect(ctl.releaseHold("hidden")).toEqual({ ok: true });
    expect(holdState()).toBe("off");
    ctl.hold("button");
    tracker.send({ dx: 100 });
    await vi.waitFor(() => expect(holdState()).toBe("off"), { timeout: 4500 });
    expect(ctl.releaseHold("blur")).toEqual({ ok: true });
    expect(holdState()).toBe("off");
    expect(holdEvents()).toEqual([[true, "button"], [false, "camera"]]);
  });

  it("refuses an unknown reason and leaves Hold alone", async () => {
    await fly();
    ctl.hold("button");
    expect(ctl.releaseHold("mouse").ok).toBe(false);
    expect(holdState()).toBe("no-camera");
  });
});

describe("Hold log lines", () => {
  it("log a nudge with the drift behind it, and only when the nudge changes", async () => {
    await fly();
    ctl.hold("button");
    tracker.send({ dx: 100, ds: 1.05 });
    tracker.send({ dx: 0 });
    const lines = () => ctl.snapshot().log.map((e) => e.text).filter((t) => t.startsWith("Hold nudge"));
    expect(lines()).toEqual(["Hold nudge lr 10 fb -10 (driftX 100.0 px, driftZ 0.049)"]);
  });
});

describe("Hold rule 4: no fresh message for 2 s turns Hold off", () => {
  it("goes off with why camera, and shows no-camera on the way", async () => {
    await fly();
    ctl.hold("button");
    tracker.send({ dx: 100 });
    expect(holdState()).toBe("holding");
    await vi.waitFor(() => expect(holdState()).toBe("no-camera"), { timeout: 1500 });
    await vi.waitFor(() => expect(holdState()).toBe("off"), { timeout: 3000 });
    expect(holdEvents()).toEqual([[true, "button"], [false, "camera"]]);
  });
});

describe("Hold rule 5: emergency, land, link lost and leaving flying turn Hold off", () => {
  it("emergency", async () => {
    await fly();
    ctl.hold("button");
    await ctl.emergency();
    expect(holdEvents()).toEqual([[true, "button"], [false, "emergency"]]);
  });

  it("land", async () => {
    await fly();
    ctl.hold("button");
    void ctl.land();
    expect(holdEvents()).toEqual([[true, "button"], [false, "land"]]);
  });

  it("link lost", async () => {
    await fly();
    ctl.hold("button");
    await fake!.close();
    fake = undefined;
    await vi.waitFor(() => expect(holdEvents().at(-1)).toEqual([false, "link"]), { timeout: 3000 });
    expect(holdState()).toBe("unavailable");
  });

  it("leaving the flying phase", async () => {
    await fly();
    ctl.hold("button");
    // the session is reached directly, so nothing in the controller sees an emergency or a land first
    await (ctl as unknown as { session: { emergency(): Promise<unknown> } }).session.emergency();
    await vi.waitFor(() => expect(holdEvents().at(-1)?.[0]).toBe(false), { timeout: 2000 });
    expect(holdEvents().at(-1)![1]).not.toBe("button");
  });
});

describe("Hold rule 6: the pilot wins inside the rc loop", () => {
  it("a small stick input cancels Hold and is sent alone, never mixed with the nudge", async () => {
    await fly();
    ctl.hold("button");
    tracker.send({ dx: 100 });
    await vi.waitFor(() => expect(rcSent).toContain("rc 10 0 0 0"), { timeout: 1000 });
    rcSent.length = 0;
    ctl.setSticks({ lr: 0, fb: 0, ud: 0, yaw: 4 });
    await vi.waitFor(() => expect(rcSent).toContain("rc 0 0 0 4"), { timeout: 1000 });
    expect(holdState()).toBe("off");
    expect(rcSent.at(-1)).toBe("rc 0 0 0 4");
  });
});

describe("Hold rule 7: every switch is logged", () => {
  it("records on and off events with the source and the reason", async () => {
    await fly();
    ctl.hold("key");
    tracker.send();
    ctl.hold("button");
    ctl.hold("pad");
    await ctl.emergency();
    expect(holdEvents()).toEqual([[true, "key"], [false, "button"], [true, "pad"], [false, "emergency"]]);
    const path = ctl.snapshot().logPath!;
    const events = readFileSync(path, "utf8").trim().split("\n").map((l) => JSON.parse(l) as Record<string, unknown>);
    const on = events.find((e) => e.type === "hold" && e.on === true)!;
    expect(typeof on.t).toBe("string");
    expect(typeof on.ms).toBe("number");
  });

  it("clears the assist sticks when Hold goes off", async () => {
    await fly();
    ctl.hold("button");
    tracker.send({ dx: 100 });
    await vi.waitFor(() => expect(rcSent).toContain("rc 10 0 0 0"), { timeout: 1000 });
    ctl.hold("button");
    rcSent.length = 0;
    await vi.waitFor(() => expect(rcSent.length).toBeGreaterThan(2), { timeout: 1000 });
    expect(rcSent.every((t) => t === "rc 0 0 0 0")).toBe(true);
  });
});
