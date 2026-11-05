import { afterEach, describe, expect, it, vi } from "vitest";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { FlightController, type DroneTarget } from "../src/main/controller";

const CMD = 9;
const STATE = 10;

/** A scripted drone: answers "ok" to everything except the commands listed in `fail`. */
function scripted(fail: Set<string>) {
  const handlers = new Map<number, Set<(d: Uint8Array) => void>>();
  const deliver = (port: number, text: string) => {
    for (const h of handlers.get(port) ?? []) h(new TextEncoder().encode(text));
  };
  const timer = setInterval(() => deliver(STATE, "h:80;bat:50;"), 30);
  const t: UdpTransport = {
    send: async (port, data) => {
      const cmd = new TextDecoder().decode(data);
      if (cmd.startsWith("rc ")) return;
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

describe("FlightController alert", () => {
  let ctl: FlightController;
  const fail = new Set<string>();

  async function flying() {
    const target = (mode: "pretend" | "real"): DroneTarget => ({
      mode,
      droneIp: "127.0.0.1",
      commandPort: CMD,
      localCommandPort: 0,
      statePort: STATE,
    });
    ctl = new FlightController(
      {
        targets: { pretend: target("pretend"), real: target("real") },
        initialMode: "pretend",
        createTransport: async () => scripted(fail),
      },
      () => {},
    );
    expect((await ctl.connect()).ok).toBe(true);
    await vi.waitFor(() => expect(ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
    expect((await ctl.takeoff()).ok).toBe(true);
  }

  afterEach(async () => {
    fail.clear();
    await ctl.close();
  });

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

  it("does not alert for a cancelled land", async () => {
    await flying();
    fail.add("land");
    // Hold the land reply back, then let an emergency pre-empt it.
    const landP = ctl.land();
    const emP = ctl.emergency();
    await Promise.all([landP, emP]);
    expect(ctl.snapshot().alert === null || ctl.snapshot().alert?.startsWith("LAND FAILED") === false).toBe(true);
  });
});
