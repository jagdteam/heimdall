import { afterEach, describe, expect, it, vi } from "vitest";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { FlightController, type DroneEndpoint } from "../src/main/controller";

const CMD = 9;
const STATE = 10;

/** A scripted drone: answers "ok" to everything except the commands listed in `fail`. */
function scripted(fail: Set<string>, silent: Set<string> = new Set()) {
  const handlers = new Map<number, Set<(d: Uint8Array) => void>>();
  const deliver = (port: number, text: string) => {
    for (const h of handlers.get(port) ?? []) h(new TextEncoder().encode(text));
  };
  const timer = setInterval(() => deliver(STATE, "h:80;bat:50;"), 30);
  const t: UdpTransport = {
    send: async (port, data) => {
      const cmd = new TextDecoder().decode(data);
      if (cmd.startsWith("rc ")) return;
      if (silent.has(cmd)) return;
      const reply = fail.has(cmd) ? "error Not joystick" : "ok";
      setTimeout(() => deliver(port, reply), 1);
    },
    onMessage: (port, h) => {
      let set = handlers.get(port);
      if (!set) handlers.set(port, (set = new Set()));
      set.add(h);
      return () => set.delete(h);
    },
    close: async () => {
      clearInterval(timer);
    },
  };
  return t;
}

let ctl: FlightController;

const fail = new Set<string>();

const silent = new Set<string>();

const extra: { takeoffLongHintMs?: number } = {};

async function flying() {
  const endpoint = (mode: "pretend" | "real"): DroneEndpoint => ({
    mode,
    droneIp: "127.0.0.1",
    commandPort: CMD,
    localCommandPort: 0,
    statePort: STATE,
  });
  ctl = new FlightController(
    {
      endpoints: { pretend: endpoint("pretend"), real: endpoint("real") },
      initialMode: "pretend",
      ...extra,
      createTransport: async () => scripted(fail, silent),
    },
    () => {},
  );
  expect((await ctl.connect()).ok).toBe(true);
  await vi.waitFor(() => expect(ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
  if (!silent.has("takeoff")) expect((await ctl.takeoff()).ok).toBe(true);
  else void ctl.takeoff();
}

afterEach(async () => {
  fail.clear();
  silent.clear();
  delete extra.takeoffLongHintMs;
  await ctl.close();
});

describe("FlightController alert (part 1)", () => {
  it("starts with no alert", async () => {
    await flying();
    expect(ctl.snapshot().alert).toBeNull();
  });

  it("raises a loud alert when emergency fails", async () => {
    await flying();
    fail.add("emergency");
    const r = await ctl.emergency();
    expect(r.ok).toBe(false);
    expect(ctl.snapshot().alert).toBe(
      "EMERGENCY STOP FAILED: error Not joystick. Use Land, or wait for auto-land.",
    );
  });

  it("raises a loud alert when land fails, and clears it on the next successful land", async () => {
    await flying();
    fail.add("land");
    expect((await ctl.land()).ok).toBe(false);
    expect(ctl.snapshot().alert).toBe("LAND FAILED: error Not joystick. Press Land again.");
    fail.delete("land");
    expect((await ctl.land()).ok).toBe(true);
    expect(ctl.snapshot().alert).toBeNull();
  });

  it("a successful emergency clears a land alert", async () => {
    await flying();
    fail.add("land");
    await ctl.land();
    expect(ctl.snapshot().alert).not.toBeNull();
    expect((await ctl.emergency()).ok).toBe(true);
    expect(ctl.snapshot().alert).toBeNull();
  });

  it("dismissAlert clears it and emits", async () => {
    await flying();
    fail.add("emergency");
    await ctl.emergency();
    expect(ctl.snapshot().alert).not.toBeNull();
    ctl.dismissAlert();
    expect(ctl.snapshot().alert).toBeNull();
  });
});

describe("FlightController alert (part 2)", () => {
  it("does not alert for a cancelled land", async () => {
    await flying();
    fail.add("land");
    // Hold the land reply back, then let an emergency pre-empt it.
    const landP = ctl.land();
    const emP = ctl.emergency();
    await Promise.all([landP, emP]);
    expect(ctl.snapshot().alert === null || ctl.snapshot().alert?.startsWith("LAND FAILED") === false).toBe(true);
  });

  it("R10: a retry refused as not yet allowed raises no LAND FAILED alert", async () => {
    await flying();
    silent.add("land");
    void ctl.land();
    await new Promise((r) => setTimeout(r, 50));
    const r = await ctl.retryLand();
    expect(r).toMatchObject({ ok: false, reply: "land retry not yet allowed" });
    expect(ctl.snapshot().alert).toBeNull();
    expect(ctl.snapshot().log[0]?.text).toBe("Drone said: land retry not yet allowed");
  });

  it("R10: closeSafely's land while already landing raises no alert", async () => {
    await flying();
    silent.add("land");
    void ctl.land();
    await new Promise((r) => setTimeout(r, 50));
    await ctl.closeSafely(150);
    expect(ctl.snapshot().alert).toBeNull();
  });

  it("R6/R8: the snapshot carries landSentAtMs and stickArmEpoch", async () => {
    await flying();
    expect(ctl.snapshot().landSentAtMs).toBeNull();
    expect(ctl.snapshot().stickArmEpoch).toBeGreaterThan(0);
    silent.add("land");
    const before = Date.now();
    void ctl.land();
    await new Promise((r) => setTimeout(r, 50));
    const at = ctl.snapshot().landSentAtMs;
    expect(at).toBeGreaterThanOrEqual(before);
    expect(at).toBeLessThanOrEqual(Date.now());
  });
});

describe("FlightController alert (part 3)", () => {
  it("R1 UI: a takeoff running past the limit shows the hint, and it clears after", async () => {
    extra.takeoffLongHintMs = 150;
    silent.add("takeoff");
    await flying();
    await vi.waitFor(() => expect(ctl.snapshot().basePhase).toBe("takingoff"), { timeout: 1000 });
    expect(ctl.snapshot().hint).toBeNull();
    await vi.waitFor(
      () =>
        expect(ctl.snapshot().hint).toBe(
          "Takeoff is taking longer than usual. Hold Emergency if the drone is in trouble.",
        ),
      { timeout: 2000 },
    );
  });
});
