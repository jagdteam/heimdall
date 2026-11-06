import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController } from "../src/main/controller";
import { FlightRecorder } from "../src/main/flight-recorder";
import { viewModel } from "../src/renderer/view-model";

const STATE_PORT = 18994;
type Ev = Record<string, unknown> & { type: string };

describe("FlightController motor stop", () => {
  let fake: FakeTello;
  let ctl: FlightController;
  let dir: string;

  beforeEach(async () => {
    dir = mkdtempSync(join(tmpdir(), "gj-ctl-motor-"));
    // emergencyReply defaults to false: the real drone often sends no "ok"
    fake = await startFakeTello({
      host: "127.0.0.1",
      commandPort: 0,
      stateTargetPort: STATE_PORT,
      stateIntervalMs: 20,
      takeoffDelayMs: 50,
      landDelayMs: 100,
      moveDelayMs: 50,
    });
    ctl = new FlightController(
      {
        targets: {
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

  const events = (): Ev[] =>
    readFileSync(ctl.snapshot().logPath!, "utf8").trim().split("\n").map((l) => JSON.parse(l) as Ev);

  it("an emergency with no reply, confirmed by the motors stopping, shows no EMERGENCY STOP FAILED", async () => {
    const r = await ctl.emergency();
    expect(r).toEqual({ ok: true, reply: "confirmed by state" });
    const snap = ctl.snapshot();
    expect(snap.alert).toBeNull();
    expect(snap.log.map((l) => l.text)).toContain("Emergency confirmed: motors stopped");
    expect(snap.log.map((l) => l.text).join("\n")).not.toContain("No answer");
    expect(events().some((e) => e.type === "alert" && String(e.text).includes("EMERGENCY STOP FAILED"))).toBe(false);
    expect(snap.basePhase).toBe("sdk");
  });

  it("a crash raises the alert, an error log line and a motors-stopped event, and stops the sticks", async () => {
    ctl.setSticks({ lr: 0, fb: 30, ud: 0, yaw: 0 });
    await vi.waitFor(() => expect(fake.rcCount).toBeGreaterThan(3), { timeout: 1000 });
    fake.crash();
    await vi.waitFor(() => expect(ctl.snapshot().basePhase).toBe("sdk"), { timeout: 5000 });
    const snap = ctl.snapshot();
    expect(snap.alert).toBe("DRONE DOWN — motors stopped. Check the drone.");
    expect(snap.log[0]!.text).toBe("Drone is down: motors stopped during flight");
    const ev = events();
    expect(ev).toContainEqual(expect.objectContaining({ type: "motors-stopped", reason: "crash" }));
    expect(ev).toContainEqual(
      expect.objectContaining({ type: "log", level: "error", text: "Drone is down: motors stopped during flight" }),
    );
    expect(ev).toContainEqual(
      expect.objectContaining({ type: "alert", text: "DRONE DOWN — motors stopped. Check the drone." }),
    );
    // the view no longer says Flying, and no rc frames (sticks) go out any more
    expect(viewModel(snap).stageLabel).not.toBe("Flying");
    await new Promise((r) => setTimeout(r, 150));
    const n = fake.rcCount;
    ctl.setSticks({ lr: 0, fb: 50, ud: 0, yaw: 0 });
    await new Promise((r) => setTimeout(r, 300));
    expect(fake.rcCount).toBe(n);
  });

  it("after a crash with the link up, ground confirm is offered, clears mayBeAirborne and allows takeoff again", async () => {
    fake.crash();
    await vi.waitFor(() => expect(ctl.snapshot().basePhase).toBe("sdk"), { timeout: 5000 });
    await vi.waitFor(() => expect(ctl.snapshot().motorsDown).toBe(true), { timeout: 1000 });
    const snap = ctl.snapshot();
    expect(snap.link).toBe("ok");
    expect(snap.mayBeAirborne).toBe(true); // h reads nonsense after a crash, so it does not clear by itself
    expect(viewModel(snap).showConfirmGround).toBe(true);
    expect(viewModel(snap).takeoffEnabled).toBe(false);
    expect(await ctl.confirmOnGround()).toEqual({ ok: true });
    const after = ctl.snapshot();
    expect(after.mayBeAirborne).toBe(false);
    expect(viewModel(after).showConfirmGround).toBe(false);
    expect(after.motorsDown).toBe(false);
  });
});
