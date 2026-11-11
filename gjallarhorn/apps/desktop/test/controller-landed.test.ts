import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController } from "../src/main/controller";
import { FlightRecorder } from "../src/main/flight-recorder";

const STATE_PORT = 18995;
type Ev = Record<string, unknown> & { type: string };

describe("FlightController landing without a land reply", () => {
  let fake: FakeTello;
  let ctl: FlightController;
  let dir: string;

  beforeEach(async () => {
    dir = mkdtempSync(join(tmpdir(), "gj-ctl-landed-"));
    fake = await startFakeTello({
      host: "127.0.0.1",
      commandPort: 0,
      stateSendPort: STATE_PORT,
      stateIntervalMs: 20,
      takeoffDelayMs: 50,
      landDelayMs: 100,
      landReply: false,
    });
    ctl = new FlightController(
      {
        endpoints: {
          pretend: { mode: "pretend", droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
          real: { mode: "real", droneIp: "10.9.8.7", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
        },
        initialMode: "pretend",
        createTransport: (t) =>
          createNodeUdpTransport({
            droneIp: "127.0.0.1",
            commandPort: t.commandPort,
            statePort: STATE_PORT,
            bindAddress: "127.0.0.1",
          }),
        session: { motorStopMs: 1500 },
        recorder: new FlightRecorder({ dir }),
      },
      () => {},
    );
    await ctl.connect();
    await vi.waitFor(() => expect(ctl.snapshot().link).toBe("ok"), { timeout: 1000 });
    expect((await ctl.takeoff()).ok).toBe(true);
    await vi.waitFor(() => expect(ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
  });

  afterEach(async () => {
    await ctl.close();
    await fake.close();
    rmSync(dir, { recursive: true, force: true });
  });

  it("land with no reply, then the motors stop: Landed, no DRONE DOWN alert, reason landed", async () => {
    const r = await ctl.land();
    expect(r).toEqual({ ok: true, reply: "confirmed by state" });
    const snap = ctl.snapshot();
    expect(snap.alert).toBeNull();
    expect(snap.basePhase).toBe("sdk");
    expect(snap.log.map((l) => l.text)).toContain("Landed: motors stopped");
    expect(snap.log.map((l) => l.text).join("\n")).not.toContain("Drone is down");
    const ev = readFileSync(snap.logPath!, "utf8").trim().split("\n").map((l) => JSON.parse(l) as Ev);
    expect(ev).toContainEqual(expect.objectContaining({ type: "motors-stopped", reason: "landed" }));
    expect(ev).toContainEqual(expect.objectContaining({ type: "log", level: "info", text: "Landed: motors stopped" }));
    expect(ev.some((e) => e.type === "alert" && e.text !== null)).toBe(false);
  });
});
