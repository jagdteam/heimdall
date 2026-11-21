/// <reference types="node" />
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController } from "../src/main/controller";
import { FlightRecorder } from "../src/main/flight-recorder";

const STATE_PORT = 18975;

let fake: FakeTello;
let ctl: FlightController;
let dir: string;

beforeEach(async () => {
  dir = mkdtempSync(join(tmpdir(), "gj-ctl-mark-"));
  fake = await startFakeTello({ host: "127.0.0.1", commandPort: 0, stateSendPort: STATE_PORT });
  const endpoint = { droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT };
  ctl = new FlightController(
    {
      endpoints: { pretend: { mode: "pretend", ...endpoint }, real: { mode: "real", ...endpoint } },
      initialMode: "pretend",
      recorder: new FlightRecorder({ dir }),
      createTransport: (t) =>
        createNodeUdpTransport({
          droneIp: "127.0.0.1",
          commandPort: t.commandPort,
          statePort: STATE_PORT,
          bindAddress: "127.0.0.1",
        }),
    },
    () => {},
  );
});

afterEach(async () => {
  await ctl.close();
  await fake.close();
  rmSync(dir, { recursive: true, force: true });
});

/** The parsed lines of a flight log. */
function lines(path: string): Array<{ type: string; [k: string]: unknown }> {
  return readFileSync(path, "utf8").trim().split("\n").map((l) => JSON.parse(l));
}

describe("FlightController Mark", () => {
  it("is refused, and writes nothing, when no flight is being recorded", async () => {
    expect(ctl.snapshot().recording).toBe(false);
    expect(ctl.mark()).toEqual({ ok: false, message: "No flight is being recorded" });
  });

  it("records mark events numbered 1, 2, 3", async () => {
    expect((await ctl.connect()).ok).toBe(true);
    expect(ctl.snapshot().recording).toBe(true);
    expect(ctl.mark()).toEqual({ ok: true, n: 1 });
    expect(ctl.mark()).toEqual({ ok: true, n: 2 });
    expect(ctl.mark()).toEqual({ ok: true, n: 3 });
    const path = ctl.snapshot().logPath!;
    await ctl.disconnect();
    const marks = lines(path).filter((l) => l.type === "mark");
    expect(marks.map((m) => m.n)).toEqual([1, 2, 3]);
    expect(marks.every((m) => typeof m.t === "string" && typeof m.ms === "number")).toBe(true);
  });

  it("starts again at 1 in each new flight log", async () => {
    await ctl.connect();
    ctl.mark();
    ctl.mark();
    await ctl.disconnect();
    expect(ctl.snapshot().recording).toBe(false);
    expect(ctl.mark().ok).toBe(false);
    await ctl.connect();
    expect(ctl.mark()).toEqual({ ok: true, n: 1 });
    const path = ctl.snapshot().logPath!;
    await ctl.disconnect();
    expect(lines(path).filter((l) => l.type === "mark").map((m) => m.n)).toEqual([1]);
  });

  it("never sends anything to the drone", async () => {
    await ctl.connect();
    const before = [...fake.received];
    const path = ctl.snapshot().logPath!;
    const sendsBefore = lines(path).filter((l) => l.type === "send").length;
    ctl.mark();
    ctl.mark();
    expect(fake.received).toEqual(before);
    expect(fake.received.some((c) => c.toLowerCase().includes("mark"))).toBe(false);
    const after = lines(path);
    expect(after.filter((l) => l.type === "send" && String(l.text).toLowerCase().includes("mark"))).toEqual([]);
    expect(after.filter((l) => l.type === "send").length).toBe(sendsBefore);
  });
});
