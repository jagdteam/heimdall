import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, expect, vi } from "vitest";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController } from "../src/main/controller";
import { FlightRecorder } from "../src/main/flight-recorder";

/** The state port the fake drone sends to in the real-UDP tests. */
export const STATE_PORT = 18980;

// ---------- real UDP against the fake drone ----------

/** One controller test rig on real UDP: a fake drone, the controller under test, and switches the tests flip. */
export interface H {
  fake: FakeTello;
  ctl: FlightController;
  dir: string;
  closes: number;
  dropCommand: boolean;
  /** While true, land and emergency sends reject. */
  failSend: boolean;
  errorHandlers: Set<(e: Error) => void>;
  onSnap?: (s: import("../src/main/controller").Snapshot) => void;
}

/** Every rig made so far; the cleanup closes them after each test. */
const live: H[] = [];

/** Wrap a real transport so the rig can drop "command", fail land and emergency sends, and raise socket errors. */
function wrapTransport(inner: UdpTransport, h: H): UdpTransport & { onError: (fn: (e: Error) => void) => () => void } {
  const wrapped: UdpTransport & { onError: (fn: (e: Error) => void) => () => void } = {
    send: (port, data) => {
      const text = Buffer.from(data).toString("ascii");
      if (h.dropCommand && text === "command") return Promise.resolve();
      if (h.failSend && (text === "land" || text === "emergency")) return Promise.reject(new Error("socket gone"));
      return inner.send(port, data);
    },
    onMessage: (port, handler) => inner.onMessage(port, handler),
    close: () => {
      h.closes++;
      return inner.close();
    },
    onError: (fn) => {
      h.errorHandlers.add(fn);
      return () => h.errorHandlers.delete(fn);
    },
  };
  return wrapped;
}

/** Start a fake drone and a controller wired to it, with a throwaway log folder. */
export async function harness(): Promise<H> {
  const dir = mkdtempSync(join(tmpdir(), "gj-hard-"));
  const fake = await startFakeTello({
    host: "127.0.0.1",
    commandPort: 0,
    stateSendPort: STATE_PORT,
    stateIntervalMs: 50,
    takeoffDelayMs: 100,
    landDelayMs: 100,
  });
  const h = { fake, dir, closes: 0, dropCommand: false, failSend: false, errorHandlers: new Set() } as unknown as H;
  h.ctl = new FlightController(
    {
      endpoints: {
        pretend: { mode: "pretend", droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
        real: { mode: "real", droneIp: "10.9.8.7", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT },
      },
      initialMode: "pretend",
      createTransport: async (t) => {
        const inner = await createNodeUdpTransport({
          droneIp: "127.0.0.1",
          commandPort: t.commandPort,
          statePort: STATE_PORT,
          bindAddress: "127.0.0.1",
        });
        return wrapTransport(inner, h);
      },
      session: { link: { degradedMs: 150, lostMs: 300 } },
      recorder: new FlightRecorder({ dir }),
    },
    (s) => h.onSnap?.(s),
  );
  live.push(h);
  return h;
}

/** Register, in the calling test file, the cleanup that closes every rig after each test. */
export function registerHarnessCleanup(): void {
  afterEach(async () => {
  for (const h of live.splice(0)) {
    await h.ctl.close();
    await h.fake.close();
    rmSync(h.dir, { recursive: true, force: true });
  }
  });
}

/** Take off, then stop the fake drone's state so the link is lost. */
export async function flyThenLoseLink(h: H) {
  expect((await h.ctl.connect()).ok).toBe(true);
  await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).not.toBeNull(), { timeout: 1000 });
  expect((await h.ctl.takeoff()).ok).toBe(true);
  await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
  h.fake.setStateEnabled(false);
  await vi.waitFor(() => expect(h.ctl.snapshot().phase).toBe("lost"), { timeout: 3000 });
}

/** The flight log events written so far, parsed. */
export const events = (h: H) =>
  readFileSync(h.ctl.snapshot().logPath!, "utf8").trim().split("\n").map((l) => JSON.parse(l) as Record<string, unknown>);
