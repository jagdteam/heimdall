import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { startFakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController } from "../src/main/controller";
import { FlightRecorder } from "../src/main/flight-recorder";
import { wrapTransport } from "../src/main/recording-transport";
import { renderFlightReport } from "../src/main/flight-report";

const STATE_PORT = 18982;
const SESSION = { mode: "pretend", droneIp: "127.0.0.1", commandPort: 8889, statePort: 8890, appVersion: "0.0.0" };
const enc = (s: string) => new TextEncoder().encode(s);
type Ev = Record<string, unknown> & { type: string };
const lines = (p: string) => readFileSync(p, "utf8").trim().split("\n").map((l) => JSON.parse(l) as Ev);

let dir: string;
beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "gj-errlog-"));
});
afterEach(() => {
  vi.useRealTimers();
  rmSync(dir, { recursive: true, force: true });
});

describe("controller log lines in the flight log", () => {
  it("records error lines with level error and others with level info", async () => {
    const fake = await startFakeTello({ host: "127.0.0.1", commandPort: 0, stateSendPort: STATE_PORT, stateIntervalMs: 50 });
    const ctl = new FlightController(
      {
        endpoints: {
          pretend: { mode: "pretend", droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
          real: { mode: "real", droneIp: "10.9.8.7", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
        },
        initialMode: "pretend",
        createTransport: (t) =>
          createNodeUdpTransport({ droneIp: "127.0.0.1", commandPort: t.commandPort, statePort: STATE_PORT, bindAddress: "127.0.0.1" }),
        recorder: new FlightRecorder({ dir }),
      },
      () => {},
    );
    try {
      await ctl.connect();
      await vi.waitFor(() => expect(ctl.snapshot().heightCm).not.toBeNull(), { timeout: 1000 });
      const path = ctl.snapshot().logPath!;
      expect((await ctl.land()).ok).toBe(false); // the drone says error on the ground
      await ctl.disconnect();
      const logs = lines(path).filter((e) => e.type === "log");
      expect(logs).toEqual(
        expect.arrayContaining([
          expect.objectContaining({ text: "Connect", level: "info" }),
          expect.objectContaining({ text: expect.stringMatching(/^Drone said: /), level: "error" }),
        ]),
      );
    } finally {
      await ctl.close();
      await fake.close();
    }
  });
});

describe("wrapTransport send errors", () => {
  const events = (r: FlightRecorder) => lines(r.path!).slice(1);
  const failing = (): UdpTransport => ({
    send: () => Promise.reject(new Error("boom")),
    onMessage: () => () => {},
    close: async () => {},
  });

  it("records an error event and rethrows when send rejects", async () => {
    const r = new FlightRecorder({ dir });
    r.start(SESSION);
    const t = wrapTransport(failing(), r, 8889);
    await expect(t.send(8889, enc("takeoff"))).rejects.toThrow("boom");
    expect(events(r)).toMatchObject([
      { type: "send", port: 8889, text: "takeoff" },
      { type: "error", message: "send failed: 8889 takeoff: boom" },
    ]);
  });

  it("records at most one rc send error per second", async () => {
    vi.useFakeTimers();
    const r = new FlightRecorder({ dir });
    r.start(SESSION);
    const t = wrapTransport(failing(), r, 8889);
    for (let i = 0; i < 5; i++) await expect(t.send(8889, enc("rc 0 0 0 0"))).rejects.toThrow("boom");
    expect(events(r).filter((e) => e.type === "error")).toHaveLength(1);
    vi.advanceTimersByTime(1100);
    await expect(t.send(8889, enc("rc 0 0 0 0"))).rejects.toThrow("boom");
    expect(events(r).filter((e) => e.type === "error")).toHaveLength(2);
  });
});

describe("flight report log and error events", () => {
  const at = (ms: number) => ({ t: new Date(Date.UTC(2026, 10, 5, 12, 0, 0) + ms).toISOString(), ms });
  it("lists log lines (errors highlighted) and error events", () => {
    const html = renderFlightReport(
      [
        { ...at(0), type: "session", mode: "real", droneIp: "192.168.10.1", commandPort: 8889, statePort: 8890, appVersion: "1" },
        { ...at(100), type: "log", text: "Connect", level: "info" },
        { ...at(200), type: "log", text: "No answer from the drone", level: "error" },
        { ...at(300), type: "error", message: "send failed: 8889 land: boom" },
      ],
      "Logs",
    );
    expect(html).toContain("send failed: 8889 land: boom");
    expect(html).toMatch(/<tr class="fail"><td class="t">[^<]*<\/td><td class="k">log<\/td><td>No answer/);
    expect(html).toMatch(/<tr><td class="t">[^<]*<\/td><td class="k">log<\/td><td>Connect/);
  });
});
