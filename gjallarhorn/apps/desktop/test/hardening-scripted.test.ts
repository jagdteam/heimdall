import { describe, expect, it } from "vitest";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { FlightController, type DroneEndpoint } from "../src/main/controller";


/** A state port number the scripted transport pretends to listen on; no socket is opened. */
const STATE_PORT = 18980;
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

// ---------- scripted transport: the test feeds the state packets ----------

function stateText(h: number): string {
  return `pitch:0;roll:0;yaw:0;vgx:0;vgy:0;vgz:0;templ:60;temph:62;tof:10;h:${h};bat:90;baro:1.0;time:0;agx:0;agy:0;agz:-999;`;
}

function scripted() {
  const handlers = new Map<number, Set<(d: Uint8Array) => void>>();
  const sent: string[] = [];
  const transport: UdpTransport = {
    send: async (port, data) => {
      const text = Buffer.from(data).toString("ascii");
      if (text.startsWith("rc ")) return;
      sent.push(text);
      setTimeout(() => {
        for (const h of [...(handlers.get(port) ?? [])]) h(new TextEncoder().encode("ok"));
      }, 0);
    },
    onMessage: (port, handler) => {
      let set = handlers.get(port);
      if (!set) handlers.set(port, (set = new Set()));
      set.add(handler);
      return () => {
        set!.delete(handler);
      };
    },
    close: async () => {},
  };
  const feed = (h: number) => {
    for (const fn of [...(handlers.get(STATE_PORT) ?? [])]) fn(new TextEncoder().encode(stateText(h)));
  };
  return { transport, feed, sent };
}

function scriptedController() {
  const s = scripted();
  const endpoint: DroneEndpoint = { mode: "pretend", droneIp: "127.0.0.1", commandPort: 8889, localCommandPort: 0, statePort: STATE_PORT };
  const ctl = new FlightController(
    {
      endpoints: { pretend: endpoint, real: { ...endpoint, mode: "real" } },
      initialMode: "pretend",
      createTransport: async () => s.transport,
      session: { link: { degradedMs: 5000, lostMs: 10000 } },
    },
    () => {},
  );
  return { ctl, ...s };
}

describe("mayBeAirborne clears only after 3 consecutive fresh h == 0 samples (part 1)", () => {
  it("survives 1 or 2 samples and clears on the third", async () => {
    const t = scriptedController();
    try {
      expect((await t.ctl.connect()).ok).toBe(true);
      t.feed(50);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(false);
    } finally {
      await t.ctl.close();
    }
  });

  it("an h > 0 sample resets the count", async () => {
    const t = scriptedController();
    try {
      await t.ctl.connect();
      t.feed(50);
      t.feed(0);
      t.feed(0);
      t.feed(50);
      t.feed(0);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(false);
    } finally {
      await t.ctl.close();
    }
  });
});

describe("mayBeAirborne clears only after 3 consecutive fresh h == 0 samples (part 2)", () => {
  it("h == 0 samples received while takingoff, flying or landing never count", async () => {
    const t = scriptedController();
    try {
      await t.ctl.connect();
      t.feed(0);
      expect((await t.ctl.takeoff()).ok).toBe(true);
      expect(t.ctl.snapshot().basePhase).toBe("flying");
      for (let i = 0; i < 6; i++) t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
    } finally {
      await t.ctl.close();
    }
  });

  it("a late land or emergency ok does not clear it", async () => {
    const t = scriptedController();
    try {
      await t.ctl.connect();
      t.feed(0);
      await t.ctl.takeoff();
      expect((await t.ctl.land()).ok).toBe(true);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      expect((await t.ctl.takeoff()).ok).toBe(true);
      expect((await t.ctl.emergency()).ok).toBe(true);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      t.feed(0);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(true);
      t.feed(0);
      expect(t.ctl.snapshot().mayBeAirborne).toBe(false);
    } finally {
      await t.ctl.close();
    }
  });
});

