import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { CommandQueue, type CommandResult } from "../src/queue";
import * as c from "../src/commands";
import { FakeTransport } from "./fake-transport";

const PORT = 8889;
const flush = () => vi.advanceTimersByTimeAsync(0);

let t: FakeTransport;

let q: CommandQueue;

beforeEach(() => {
  vi.useFakeTimers();
  t = new FakeTransport();
  q = new CommandQueue(t);
});

afterEach(() => {
  q.dispose();
  vi.useRealTimers();
});

const texts = () => t.sent.map((s) => s.text);

describe("CommandQueue (part 1)", () => {
  it("sends one command and resolves on ok", async () => {
    const p = q.enqueue(c.command());
    await flush();
    expect(t.sent).toEqual([{ port: PORT, text: "command" }]);
    expect(q.inFlight?.text).toBe("command");
    t.emit(PORT, "ok");
    await expect(p).resolves.toEqual({ ok: true, reply: "ok" });
    expect(q.inFlight).toBeNull();
  });

  it("spaces commands by minGapMs after the resolve", async () => {
    const p1 = q.enqueue(c.command());
    const p2 = q.enqueue(c.streamon());
    await flush();
    expect(q.waiting).toBe(1);
    vi.advanceTimersByTime(50);
    t.emit(PORT, "ok");
    await p1;
    await vi.advanceTimersByTimeAsync(99);
    expect(texts()).toEqual(["command"]);
    await vi.advanceTimersByTimeAsync(1);
    expect(texts()).toEqual(["command", "streamon"]);
    t.emit(PORT, "ok");
    await expect(p2).resolves.toMatchObject({ ok: true });
  });

  it("times out and never retries", async () => {
    const p = q.enqueue(c.command());
    await flush();
    await vi.advanceTimersByTimeAsync(7000);
    await expect(p).resolves.toEqual({ ok: false, reason: "timeout" });
    await vi.advanceTimersByTimeAsync(60000);
    expect(texts()).toEqual(["command"]);
  });

  it("drops a late reply with nothing in flight", async () => {
    const p = q.enqueue(c.command());
    await flush();
    await vi.advanceTimersByTimeAsync(7000);
    await p;
    expect(() => t.emit(PORT, "ok")).not.toThrow();
    expect(q.inFlight).toBeNull();
  });
});

describe("CommandQueue (part 2)", () => {
  it("ignores a garbage first reply to command and connects on the following ok", async () => {
    const p = q.enqueue(c.command());
    await flush();
    t.emitBytes(PORT, new Uint8Array([0xcc, 0x56, 0x55, 0x26, 0x6b, 0x00]));
    await flush();
    expect(q.inFlight?.text).toBe("command");
    t.emitBytes(PORT, new Uint8Array([0x56, 0x57, 0x80, 0xfe, 0x3b]));
    await flush();
    expect(q.inFlight?.text).toBe("command");
    t.emit(PORT, "ok");
    await expect(p).resolves.toEqual({ ok: true, reply: "ok" });
  });

  it("still fails command on a real error reply after garbage", async () => {
    const p = q.enqueue(c.command());
    await flush();
    t.emitBytes(PORT, new Uint8Array([0xcc, 0x56, 0x57, 0x3b, 0x56, 0x5b, 0x00]));
    t.emit(PORT, "error");
    await expect(p).resolves.toEqual({ ok: false, reason: "error", reply: "error" });
  });

  it("fails command at once on a readable reply that is not ok or error", async () => {
    const p = q.enqueue(c.command());
    await flush();
    t.emit(PORT, "unknown command");
    await expect(p).resolves.toEqual({ ok: false, reason: "error", reply: "unknown command" });
  });

  it("times out command if only garbage arrives", async () => {
    const p = q.enqueue(c.command());
    await flush();
    t.emitBytes(PORT, new Uint8Array([0xcc, 0x56, 0x57, 0x3b, 0x56, 0x5b, 0x00]));
    await vi.advanceTimersByTimeAsync(c.command().timeoutMs + 1);
    await expect(p).resolves.toEqual({ ok: false, reason: "timeout" });
  });

  it("maps an error reply", async () => {
    const p = q.enqueue(c.takeoff());
    await flush();
    t.emit(PORT, "error Not joystick");
    await expect(p).resolves.toEqual({ ok: false, reason: "error", reply: "error Not joystick" });
  });

  it("accepts ok in any case", async () => {
    const p = q.enqueue(c.command());
    await flush();
    t.emit(PORT, "OK\r\n");
    await expect(p).resolves.toEqual({ ok: true, reply: "OK" });
  });

  it("returns a read reply as success", async () => {
    const p = q.enqueue(c.read("battery?"));
    await flush();
    t.emit(PORT, "87\r\n");
    await expect(p).resolves.toEqual({ ok: true, reply: "87" });
  });

  it("treats an unknown reply to a non-read as error", async () => {
    const p = q.enqueue(c.up(50));
    await flush();
    t.emit(PORT, "87");
    await expect(p).resolves.toEqual({ ok: false, reason: "error", reply: "87" });
  });

  it("handles a 0xCC-prefixed ok", async () => {
    const p = q.enqueue(c.command());
    await flush();
    t.emitBytes(PORT, new Uint8Array([0xcc, 0x6f, 0x6b, 0x0d, 0x0a]));
    await expect(p).resolves.toEqual({ ok: true, reply: "ok" });
  });

  it("ignores empty replies and keeps waiting", async () => {
    const p = q.enqueue(c.command());
    await flush();
    t.emitBytes(PORT, new Uint8Array([0xcc, 0x0d]));
    expect(q.inFlight).not.toBeNull();
    t.emit(PORT, "ok");
    await expect(p).resolves.toMatchObject({ ok: true });
  });
});

describe("CommandQueue (part 3)", () => {
  it("drops datagrams when nothing is in flight", () => {
    expect(() => t.emit(PORT, "ok")).not.toThrow();
    expect(q.inFlight).toBeNull();
  });

  it("rejects rc synchronously with TypeError", () => {
    expect(() => q.enqueue(c.rc(0, 0, 0, 0))).toThrow(TypeError);
    expect(() => q.enqueue(c.rc(0, 0, 0, 0))).toThrow("rc is sent directly by the rc loop, not queued");
  });

  it("land cancels in-flight and waiting non-priority commands", async () => {
    const results: CommandResult[] = [];
    const collect = (p: Promise<CommandResult>) => void p.then((r) => results.push(r));
    collect(q.enqueue(c.forward(100)));
    await flush();
    collect(q.enqueue(c.left(30)));
    collect(q.enqueue(c.right(30)));
    const land = q.enqueue(c.land());
    await flush();
    expect(results).toEqual([
      { ok: false, reason: "cancelled" },
      { ok: false, reason: "cancelled" },
      { ok: false, reason: "cancelled" },
    ]);
    expect(texts()).toEqual(["forward 100", "land"]);
    expect(q.inFlight?.text).toBe("land");
    expect(q.waiting).toBe(0);
    t.emit(PORT, "ok");
    await expect(land).resolves.toMatchObject({ ok: true });
  });
});

describe("CommandQueue (part 4)", () => {
  it("emergency pre-empts an in-flight land and is sent immediately", async () => {
    const land = q.enqueue(c.land());
    await flush();
    const other = q.enqueue(c.up(50));
    const emg = q.enqueue(c.emergency());
    await expect(land).resolves.toEqual({ ok: false, reason: "cancelled" });
    await expect(other).resolves.toEqual({ ok: false, reason: "cancelled" });
    await flush();
    expect(texts()).toEqual(["land", "emergency"]);
    expect(q.inFlight?.text).toBe("emergency");
    expect(q.waiting).toBe(0);
    t.emit(PORT, "ok");
    await expect(emg).resolves.toMatchObject({ ok: true });
  });

  it("land enqueued while emergency is in flight waits and is sent after it", async () => {
    const emg = q.enqueue(c.emergency());
    await flush();
    const land = q.enqueue(c.land());
    await flush();
    expect(texts()).toEqual(["emergency"]);
    expect(q.waiting).toBe(1);
    t.emit(PORT, "ok");
    await expect(emg).resolves.toMatchObject({ ok: true });
    await flush();
    expect(texts()).toEqual(["emergency", "land"]);
    t.emit(PORT, "ok");
    await expect(land).resolves.toMatchObject({ ok: true });
  });

  it("priority commands ignore the gap", async () => {
    const p1 = q.enqueue(c.command());
    await flush();
    t.emit(PORT, "ok");
    await p1;
    void q.enqueue(c.land());
    await flush();
    expect(texts()).toEqual(["command", "land"]);
  });
});

describe("CommandQueue (part 5)", () => {
  it("reports send failure", async () => {
    t.failNextSend("boom");
    const p = q.enqueue(c.command());
    await expect(p).resolves.toEqual({ ok: false, reason: "send-failed", reply: "boom" });
    expect(q.inFlight).toBeNull();
  });

  it("dispose cancels everything and unsubscribes", async () => {
    const p1 = q.enqueue(c.up(50));
    await flush();
    const p2 = q.enqueue(c.down(50));
    expect(t.subscriberCount(PORT)).toBe(1);
    q.dispose();
    await expect(p1).resolves.toEqual({ ok: false, reason: "cancelled" });
    await expect(p2).resolves.toEqual({ ok: false, reason: "cancelled" });
    expect(t.subscriberCount(PORT)).toBe(0);
    await expect(q.enqueue(c.command())).resolves.toEqual({ ok: false, reason: "cancelled" });
    await vi.advanceTimersByTimeAsync(10000);
    expect(texts()).toEqual(["up 50"]);
  });

  it("cancelInFlight resolves the in-flight command as cancelled and sends the next", async () => {
    const p1 = q.enqueue(c.land());
    await flush();
    const p2 = q.enqueue(c.land());
    expect(q.cancelInFlight()).toBe(true);
    await expect(p1).resolves.toEqual({ ok: false, reason: "cancelled" });
    await flush();
    expect(texts()).toEqual(["land", "land"]);
    t.emit(PORT, "ok");
    await expect(p2).resolves.toEqual({ ok: true, reply: "ok" });
  });

  it("cancelInFlight clears the timeout and is false when idle", async () => {
    expect(q.cancelInFlight()).toBe(false);
    const p = q.enqueue(c.land());
    await flush();
    expect(q.cancelInFlight()).toBe(true);
    await expect(p).resolves.toEqual({ ok: false, reason: "cancelled" });
    expect(q.inFlight).toBeNull();
    await vi.advanceTimersByTimeAsync(30000);
    expect(vi.getTimerCount()).toBe(0);
  });
});
