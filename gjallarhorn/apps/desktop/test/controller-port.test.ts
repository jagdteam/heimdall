import { afterEach, describe, expect, it, vi } from "vitest";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { FlightController, type DroneMode, type DroneEndpoint } from "../src/main/controller";

const STATE = 10;
const NO_REPLY_HINT =
  "The drone is sending status but not answering commands. Turn the drone off and on, rejoin its Wi-Fi, then Connect.";
const GENERIC_HINT =
  "No answer from the drone. Check: laptop on the TELLO Wi-Fi? Windows Firewall allowing Gjallarhorn on Public networks?";

const endpoint = (mode: DroneMode): DroneEndpoint => ({
  mode,
  droneIp: "1.2.3.4",
  commandPort: 9,
  localCommandPort: 8889,
  statePort: STATE,
});

/** A transport where state packets flow (if `state`) but commands never get a reply. */
function deaf(state: boolean) {
  const handlers = new Set<(d: Uint8Array) => void>();
  const timer = state
    ? setInterval(() => {
        for (const h of handlers) h(new TextEncoder().encode("h:0;bat:50;"));
      }, 200)
    : undefined;
  const t: UdpTransport = {
    send: async () => {},
    onMessage: (port, h) => {
      if (port !== STATE) return () => {};
      handlers.add(h);
      return () => handlers.delete(h);
    },
    close: async () => {
      if (timer) clearInterval(timer);
    },
  };
  return t;
}

afterEach(() => {
  vi.useRealTimers();
});

function make(mode: DroneMode, createTransport: () => Promise<UdpTransport>) {
  return new FlightController(
    { endpoints: { pretend: endpoint("pretend"), real: endpoint("real") }, initialMode: mode, createTransport },
    () => {},
  );
}

describe("FlightController reconnect hints (part 1)", () => {
  it("real connect timing out while state flows gives the not-answering hint", async () => {
    vi.useFakeTimers();
    const ctl = make("real", async () => deaf(true));
    const p = ctl.connect();
    await vi.advanceTimersByTimeAsync(8000);
    expect(await p).toEqual({ ok: false, reason: "timeout" });
    expect(ctl.snapshot().hint).toBe(NO_REPLY_HINT);
    await ctl.close();
  });

  it("real connect timing out with no state keeps the generic hint", async () => {
    vi.useFakeTimers();
    const ctl = make("real", async () => deaf(false));
    const p = ctl.connect();
    await vi.advanceTimersByTimeAsync(8000);
    await p;
    expect(ctl.snapshot().hint).toBe(GENERIC_HINT);
    await ctl.close();
  });

  it("pretend connect timing out while state flows sets no hint", async () => {
    vi.useFakeTimers();
    const ctl = make("pretend", async () => deaf(true));
    const p = ctl.connect();
    await vi.advanceTimersByTimeAsync(8000);
    await p;
    expect(ctl.snapshot().hint).toBeNull();
    await ctl.close();
  });

  it("EADDRINUSE on bind returns send-failed with the busy-port hint", async () => {
    const err = Object.assign(new Error("bind EADDRINUSE 0.0.0.0:8889"), { code: "EADDRINUSE" });
    const ctl = make("real", () => Promise.reject(err));
    const r = await ctl.connect();
    expect(r).toEqual({ ok: false, reason: "send-failed", reply: err.message });
    expect(ctl.snapshot().hint).toBe(
      "Local port 8889 is busy (another Gjallarhorn, fake-tello or Tello app?). Close it and try again.",
    );
    await ctl.close();
  });
});

describe("FlightController reconnect hints (part 2)", () => {
  it("other transport failures leave the hint alone", async () => {
    const ctl = make("real", () => Promise.reject(new Error("nope")));
    await ctl.connect();
    expect(ctl.snapshot().hint).toBeNull();
    await ctl.close();
  });
});
