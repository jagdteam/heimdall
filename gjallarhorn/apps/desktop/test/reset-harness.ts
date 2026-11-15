import { mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, expect, vi } from "vitest";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController, type Snapshot } from "../src/main/controller";
import { FlightRecorder } from "../src/main/flight-recorder";

/** One parsed line of a flight log. */
export type Ev = Record<string, unknown> & { type: string };

/** What reset says while the drone is taking off. */
export const TAKEOFF_REFUSAL = "Wait for takeoff to finish, or use Emergency";
/** What reset says while the drone is flying with the link up. */
export const FLYING_REFUSAL = "Use Land or Emergency while the drone is flying";

/** One controller test rig: a fake drone, the controller under test, and counters the tests read. */
export interface H {
  fake: FakeTello;
  ctl: FlightController;
  dir: string;
  ended: string[];
  /** createTransport calls. */
  transports: number;
  /** How many times the real transport was closed. */
  closes: number;
  /** Local command ports of every transport created. */
  localPorts: number[];
  /** While true the transport silently drops the "command" text (the drone never answers it). */
  dropCommand: boolean;
  onSnap?: (s: Snapshot) => void;
}

/** Every rig made so far; the cleanup closes them after each test. */
const live: H[] = [];

/** Start a fake drone on the given state port and a controller wired to it, with a throwaway log folder. */
export async function harness(statePort: number, o: { takeoffDelayMs?: number } = {}): Promise<H> {
  const dir = mkdtempSync(join(tmpdir(), "gj-reset-"));
  const fake = await startFakeTello({
    emergencyReply: true,
    host: "127.0.0.1",
    commandPort: 0,
    stateSendPort: statePort,
    stateIntervalMs: 50,
    takeoffDelayMs: o.takeoffDelayMs ?? 100,
    landDelayMs: 100,
  });
  const h = { fake, dir, ended: [], transports: 0, closes: 0, localPorts: [], dropCommand: false } as unknown as H;
  h.ctl = new FlightController(
    {
      endpoints: {
        pretend: { mode: "pretend", droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: statePort },
        real: { mode: "real", droneIp: "10.9.8.7", commandPort: fake.port, localCommandPort: 0, statePort: statePort },
      },
      initialMode: "pretend",
      createTransport: async (t) => {
        h.transports++;
        const inner = await createNodeUdpTransport({
          droneIp: "127.0.0.1",
          commandPort: t.commandPort,
          statePort: statePort,
          bindAddress: "127.0.0.1",
        });
        h.localPorts.push((inner as unknown as { localCommandPort: number }).localCommandPort);
        return {
          send: (port, data) =>
            h.dropCommand && Buffer.from(data).toString("ascii") === "command" ? Promise.resolve() : inner.send(port, data),
          onMessage: (port, handler) => inner.onMessage(port, handler),
          close: () => {
            h.closes++;
            return inner.close();
          },
        };
      },
      session: { link: { degradedMs: 150, lostMs: 300 } },
      recorder: new FlightRecorder({ dir }),
      onSessionEnd: (p) => h.ended.push(p),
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

/** Parse a flight log file into events. */
export const read = (p: string): Ev[] => readFileSync(p, "utf8").trim().split("\n").map((l) => JSON.parse(l) as Ev);
/** How many times the fake drone received exactly this command. */
export const count = (h: H, text: string) => h.fake.received.filter((c) => c === text).length;
/** The flight log files in the rig's folder. */
export const files = (h: H) => readdirSync(h.dir).filter((f) => f.endsWith(".jsonl"));

/** Connect and wait until the first state packet arrives. */
export async function connectOnGround(h: H) {
  expect((await h.ctl.connect()).ok).toBe(true);
  await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).not.toBeNull(), { timeout: 1000 });
}

/** Take off, then stop the fake drone's state so the link is lost while the controller still thinks it is flying. */
export async function flyThenLoseLink(h: H) {
  await connectOnGround(h);
  expect((await h.ctl.takeoff()).ok).toBe(true);
  await vi.waitFor(() => expect(h.ctl.snapshot().heightCm).toBe(80), { timeout: 1000 });
  h.fake.setStateEnabled(false);
  await vi.waitFor(() => expect(h.ctl.snapshot().phase).toBe("lost"), { timeout: 3000 });
  expect(h.ctl.snapshot().basePhase).toBe("flying");
}
