/// <reference types="node" />
import { createHmac } from "node:crypto";
import dgram from "node:dgram";
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it } from "vitest";
import { TrackerListener, parseKey, verifyDatagram, type TrackerMessage } from "../src/main/tracker-listener";

interface Case {
  name: string;
  datagram: string;
  now_ms: number;
  last_seq: number | null;
  expect: { refused?: string; seq?: number; dx?: number; dy?: number; ds?: number; frame_ok?: boolean };
}
// The vectors file holds a TEST-ONLY key (bytes 0..31), never a real one.
const vectors = JSON.parse(readFileSync(new URL("./fixtures/tracker_vectors.json", import.meta.url), "utf8")) as {
  cases: Case[];
};
/** The test-only key text: bytes 0..31 as unpadded base64url (kept out of the fixture so the secret scanner stays quiet). */
const TEST_KEY_TEXT = Buffer.from(Array.from({ length: 32 }, (_, i) => i)).toString("base64url");
const key = (() => {
  const k = parseKey(TEST_KEY_TEXT);
  if (!k.ok) throw new Error("test key must parse");
  return k.key;
})();

describe("verifyDatagram over the shared vectors", () => {
  for (const c of vectors.cases) {
    it(c.name, () => {
      const r = verifyDatagram(Buffer.from(c.datagram, "utf8"), key, c.now_ms, c.last_seq);
      if (c.expect.refused) {
        expect(r).toEqual({ ok: false, reason: c.expect.refused });
      } else {
        expect(r).toEqual({
          ok: true,
          msg: { seq: c.expect.seq, ts: expect.any(Number), dx: c.expect.dx, dy: c.expect.dy, ds: c.expect.ds, ok: c.expect.frame_ok ?? true },
        });
      }
    });
  }
});

describe("parseKey", () => {
  it("accepts the test key", () => expect(parseKey(TEST_KEY_TEXT).ok).toBe(true));
  it("refuses a missing key, naming the variable", () => {
    const r = parseKey(undefined);
    expect(r.ok).toBe(false);
    expect(!r.ok && r.reason).toContain("HEIMDALL_TRACKER_KEY");
  });
  it("refuses a padded key without echoing it", () => {
    const text = Buffer.alloc(32, 7).toString("base64");
    expect(text.endsWith("=")).toBe(true);
    const r = parseKey(text);
    expect(r.ok).toBe(false);
    expect(!r.ok && r.reason).not.toContain(text);
  });
  it("refuses a short key and non-base64url text", () => {
    expect(parseKey(Buffer.alloc(31, 7).toString("base64url")).ok).toBe(false);
    expect(parseKey("not base64url!!").ok).toBe(false);
    expect(parseKey("a+b/".repeat(12)).ok).toBe(false);
  });
});

/** A free local UDP port (bound and released). */
async function freePort(): Promise<number> {
  const probe = dgram.createSocket("udp4");
  await new Promise<void>((r) => probe.bind(0, "127.0.0.1", () => r()));
  const port = probe.address().port;
  await new Promise<void>((r) => probe.close(() => r()));
  return port;
}

describe("TrackerListener", () => {
  let l: TrackerListener | undefined;
  afterEach(async () => {
    await l?.close();
  });

  /** A signed datagram for a body with the test key. */
  const sign = (body: string) => `${body}.${createHmac("sha256", key).update(body).digest("base64url")}`;

  it("is unavailable, with a reason, when the key is missing or bad", async () => {
    l = new TrackerListener({ keyText: undefined, port: 0 });
    await l.start();
    expect(l.available).toBe(false);
    expect(l.reason).toContain("HEIMDALL_TRACKER_KEY");
  });

  it("counts refusals and passes accepted messages on, newer seq only", () => {
    const now = 1000;
    l = new TrackerListener({ keyText: TEST_KEY_TEXT, now: () => now });
    const got: TrackerMessage[] = [];
    l.onMessage((m) => got.push(m));
    const body = (seq: number, ts = 1000) => `{"v":1,"seq":${seq},"ts":${ts},"sent":${ts},"dx":1,"dy":2,"ok":true}`;
    l.receive(Buffer.from(sign(body(1))));
    l.receive(Buffer.from(sign(body(1))));
    l.receive(Buffer.from(sign(body(2, -100))));
    l.receive(Buffer.from("junk"));
    l.receive(Buffer.from(sign(body(3)).replace('"dx":1', '"dx":9')));
    expect(got.map((m) => m.seq)).toEqual([1]);
    expect(l.refusals).toEqual({ malformed: 1, bad_mac: 1, too_old: 1, too_new: 0, not_newer: 1 });
  });

  it("refuses a message stamped more than 100 ms in the future", () => {
    const now = 1000;
    l = new TrackerListener({ keyText: TEST_KEY_TEXT, now: () => now });
    const got: TrackerMessage[] = [];
    l.onMessage((m) => got.push(m));
    const body = (seq: number, ts: number) => `{"v":1,"seq":${seq},"ts":${ts},"sent":${ts},"dx":1,"dy":2,"ok":true}`;
    l.receive(Buffer.from(sign(body(1, 1101))));
    expect(got).toEqual([]);
    expect(l.refusals.too_new).toBe(1);
    l.receive(Buffer.from(sign(body(2, 1100))));
    expect(got.map((m) => m.seq)).toEqual([2]);
  });

  it("accepts a restarted tracker (seq back to 0) after a 1 s gap, but not inside it", () => {
    let now = 1000;
    l = new TrackerListener({ keyText: TEST_KEY_TEXT, now: () => now, log: () => {} });
    const got: number[] = [];
    l.onMessage((m) => got.push(m.seq));
    const body = (seq: number) => `{"v":1,"seq":${seq},"ts":${now},"sent":${now},"dx":1,"dy":2,"ok":true}`;
    l.receive(Buffer.from(sign(body(5))));
    now = 1900;
    l.receive(Buffer.from(sign(body(0))));
    expect(got).toEqual([5]);
    expect(l.refusals.not_newer).toBe(1);
    now = 2100;
    l.receive(Buffer.from(sign(body(0))));
    l.receive(Buffer.from(sign(body(1))));
    l.receive(Buffer.from(sign(body(1))));
    expect(got).toEqual([5, 0, 1]);
  });

  it("logs refusals at most once per 5 s, with a count per reason", () => {
    let now = 1000;
    const lines: string[] = [];
    l = new TrackerListener({ keyText: TEST_KEY_TEXT, now: () => now, log: (t) => lines.push(t) });
    l.receive(Buffer.from("junk"));
    expect(lines).toEqual(["Tracker refused 1 message: malformed 1"]);
    now = 2000;
    l.receive(Buffer.from("junk"));
    l.receive(Buffer.from("junk2"));
    now = 5999;
    l.receive(Buffer.from("junk3"));
    expect(lines).toHaveLength(1);
    now = 6000;
    l.receive(Buffer.from("junk4"));
    expect(lines).toEqual(["Tracker refused 1 message: malformed 1", "Tracker refused 4 messages: malformed 4"]);
  });

  it("a handler that throws does not escape receive, and the others still run", () => {
    let now = 1000;
    const lines: string[] = [];
    l = new TrackerListener({ keyText: TEST_KEY_TEXT, now: () => now, log: (t) => lines.push(t) });
    const got: number[] = [];
    l.onMessage(() => {
      throw new Error("boom");
    });
    l.onMessage((m) => got.push(m.seq));
    const body = (seq: number) => `{"v":1,"seq":${seq},"ts":${now},"sent":${now},"dx":1,"dy":2,"ok":true}`;
    expect(() => l!.receive(Buffer.from(sign(body(1))))).not.toThrow();
    expect(got).toEqual([1]);
    expect(lines).toEqual(["Tracker handler failed: boom"]);
    now = 1100;
    l.receive(Buffer.from(sign(body(2))));
    expect(got).toEqual([1, 2]);
  });

  it("receives over a real UDP socket", async () => {
    const port = await freePort();
    l = new TrackerListener({ keyText: TEST_KEY_TEXT, port });
    await l.start();
    expect(l.available).toBe(true);
    const got: TrackerMessage[] = [];
    l.onMessage((m) => got.push(m));
    const ts = Date.now();
    const out = dgram.createSocket("udp4");
    const msg = sign(`{"v":1,"seq":1,"ts":${ts},"sent":${ts},"dx":3,"dy":0,"ok":true}`);
    await new Promise<void>((r) => out.send(msg, port, "127.0.0.1", () => r()));
    for (let i = 0; i < 50 && got.length === 0; i++) await new Promise((r) => setTimeout(r, 20));
    out.close();
    expect(got).toEqual([{ seq: 1, ts, dx: 3, dy: 0, ds: 1, ok: true }]);
  });

  it("is unavailable when the port is busy", async () => {
    const busy = dgram.createSocket("udp4");
    await new Promise<void>((r) => busy.bind(0, "127.0.0.1", () => r()));
    const port = busy.address().port;
    l = new TrackerListener({ keyText: TEST_KEY_TEXT, port });
    await l.start();
    busy.close();
    expect(l.available).toBe(false);
    expect(l.reason).toContain("busy");
  });
});
