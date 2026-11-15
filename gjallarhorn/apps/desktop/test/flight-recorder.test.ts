import { mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { UdpTransport } from "@gjallarhorn/tello-core";
import { FlightRecorder } from "../src/main/flight-recorder";
import { wrapTransport } from "../src/main/recording-transport";

const SESSION = { mode: "pretend", droneIp: "127.0.0.1", commandPort: 8889, statePort: 8890, appVersion: "0.0.0" };
const enc = (s: string) => new TextEncoder().encode(s);
let dir: string;
beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "gj-rec-"));
});
afterEach(() => {
  vi.useRealTimers();
  rmSync(dir, { recursive: true, force: true });
});
const lines = (p: string) =>
  readFileSync(p, "utf8").trim().split("\n").map((l) => JSON.parse(l) as Record<string, unknown>);

describe("FlightRecorder", () => {
  it("creates a flight-*.jsonl with the session line first", () => {
    const r = new FlightRecorder({ dir: join(dir, "nested") });
    const p = r.start(SESSION);
    expect(p).toMatch(/flight-\d{8}-\d{6}\.jsonl$/);
    expect(r.path).toBe(p);
    r.stop();
    const l = lines(p);
    expect(l[0]).toMatchObject({ type: "session", mode: "pretend", commandPort: 8889 });
  });

  it("writes one valid JSON line per record with t and ms", () => {
    let now = 1_000_000;
    const r = new FlightRecorder({ dir, now: () => now });
    const p = r.start(SESSION);
    now += 250;
    r.record({ type: "send", port: 8889, text: "takeoff" });
    r.record({ type: "error", message: "boom" });
    r.stop();
    const l = lines(p);
    expect(l).toHaveLength(3);
    expect(l[1]).toMatchObject({ type: "send", text: "takeoff", ms: 250 });
    expect(String(l[1]!.t)).toMatch(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/);
  });

  it("ignores record before start and stop is idempotent", () => {
    const r = new FlightRecorder({ dir });
    r.record({ type: "error", message: "early" });
    expect(readdirSync(dir)).toHaveLength(0);
    r.start(SESSION);
    r.stop();
    r.stop();
    r.record({ type: "error", message: "late" });
    expect(lines(r.path!)).toHaveLength(1);
  });

  it("does not overwrite a file started in the same second", () => {
    const fixed = () => 1_000_000;
    const a = new FlightRecorder({ dir, now: fixed });
    const b = new FlightRecorder({ dir, now: fixed });
    expect(a.start(SESSION)).not.toBe(b.start(SESSION));
  });
});

describe("wrapTransport (part 1)", () => {
  function fakeInner() {
    const sent: Array<[number, Uint8Array]> = [];
    const handlers = new Map<number, (d: Uint8Array) => void>();
    const inner: UdpTransport = {
      send: async (port, data) => void sent.push([port, data]),
      onMessage: (port, h) => {
        handlers.set(port, h);
        return () => handlers.delete(port);
      },
      close: async () => {},
    };
    return { inner, sent, handlers };
  }

  const events = (r: FlightRecorder) => lines(r.path!).slice(1);

  it("logs send and recv and forwards data unchanged", async () => {
    const { inner, sent, handlers } = fakeInner();
    const r = new FlightRecorder({ dir });
    r.start(SESSION);
    const t = wrapTransport(inner, r, 8889);
    const got: Uint8Array[] = [];
    t.onMessage(8889, (d) => got.push(d));
    const data = enc("takeoff");
    await t.send(8889, data);
    handlers.get(8889)!(enc("ok"));
    expect(sent[0]![1]).toBe(data);
    expect(got[0]).toEqual(enc("ok"));
    expect(events(r)).toMatchObject([
      { type: "send", port: 8889, text: "takeoff" },
      { type: "recv", port: 8889, text: "ok" },
    ]);
    expect(events(r)[1]).not.toHaveProperty("hex");
  });

  it("adds hex when the reply has non-printable bytes", () => {
    const { inner, handlers } = fakeInner();
    const r = new FlightRecorder({ dir });
    r.start(SESSION);
    wrapTransport(inner, r, 8889).onMessage(8889, () => {});
    handlers.get(8889)!(new Uint8Array([0xcc, 0x6f, 0x6b]));
    expect(events(r)[0]).toMatchObject({ type: "recv", text: "ok", hex: "cc 6f 6b" });
  });
});

describe("wrapTransport (part 2)", () => {
  function fakeInner() {
    const sent: Array<[number, Uint8Array]> = [];
    const handlers = new Map<number, (d: Uint8Array) => void>();
    const inner: UdpTransport = {
      send: async (port, data) => void sent.push([port, data]),
      onMessage: (port, h) => {
        handlers.set(port, h);
        return () => handlers.delete(port);
      },
      close: async () => {},
    };
    return { inner, sent, handlers };
  }

  const events = (r: FlightRecorder) => lines(r.path!).slice(1);

  it("does not record datagrams on other ports", () => {
    const { inner, handlers } = fakeInner();
    const r = new FlightRecorder({ dir });
    r.start(SESSION);
    wrapTransport(inner, r, 8889).onMessage(8890, () => {});
    handlers.get(8890)!(enc("pitch:0;"));
    expect(events(r)).toHaveLength(0);
  });
});

describe("wrapTransport (part 3)", () => {
  function fakeInner() {
    const sent: Array<[number, Uint8Array]> = [];
    const handlers = new Map<number, (d: Uint8Array) => void>();
    const inner: UdpTransport = {
      send: async (port, data) => void sent.push([port, data]),
      onMessage: (port, h) => {
        handlers.set(port, h);
        return () => handlers.delete(port);
      },
      close: async () => {},
    };
    return { inner, sent, handlers };
  }

  const events = (r: FlightRecorder) => lines(r.path!).slice(1);

  it("collapses rc frames into a change event plus one per second", async () => {
    vi.useFakeTimers();
    const { inner, sent } = fakeInner();
    const r = new FlightRecorder({ dir });
    r.start(SESSION);
    const t = wrapTransport(inner, r, 8889);
    for (let i = 0; i < 5; i++) await t.send(8889, enc("rc 0 0 0 0"));
    await t.send(8889, enc("rc 0 50 0 0"));
    await t.send(8889, enc("rc 0 50 0 0"));
    expect(sent).toHaveLength(7);
    expect(events(r)).toEqual([
      expect.objectContaining({ type: "rc", count: 1, last: "rc 0 0 0 0" }),
      expect.objectContaining({ type: "rc", count: 1, last: "rc 0 50 0 0" }),
    ]);
    vi.advanceTimersByTime(1000);
    const ev = events(r);
    expect(ev).toHaveLength(3);
    expect(ev[2]).toMatchObject({ type: "rc", count: 1, last: "rc 0 50 0 0" });
    await t.send(8889, enc("rc 0 50 0 0"));
    await t.send(8889, enc("rc 0 50 0 0"));
    vi.advanceTimersByTime(1000);
    expect(events(r)[3]).toMatchObject({ type: "rc", count: 2 });
    await t.close();
  });
});
