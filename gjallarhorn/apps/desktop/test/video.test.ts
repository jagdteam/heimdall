/// <reference types="node" />
import { afterEach, describe, expect, it, vi } from "vitest";
import dgram from "node:dgram";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ALL_FORMATS, EncodedPacketSink, FilePathSource, Input } from "mediabunny";
import { AccessUnitAssembler, NalSplitter, type UdpTransport } from "@gjallarhorn/tello-core";
import type { FlightEventInput } from "../src/main/flight-types";
import type { FrameWriter, Mp4Frame } from "../src/main/mp4-writer";
import { VideoPipeline } from "../src/main/video-pipeline";
import { VideoRecorder } from "../src/main/video-recorder";
import { VideoRelay } from "../src/main/video-relay";

const clip = new Uint8Array(
  readFileSync(new URL("../../../fixtures/synthetic/testsrc-960x720-3s.h264", import.meta.url)),
);

/** The clip's 90 frames as access units, SPS and PPS in front of each keyframe. */
function clipFrames() {
  const s = new NalSplitter();
  const units = new AccessUnitAssembler();
  const aus = [...s.push(clip), ...s.flush()].flatMap((n) => units.push(n));
  return [...aus, ...units.flush()];
}

class FakeWriter implements FrameWriter {
  frames: Mp4Frame[] = [];
  finished = false;
  failAt = -1;
  async add(frame: Mp4Frame): Promise<void> {
    if (this.frames.length === this.failAt) throw new Error("disk full");
    this.frames.push(frame);
  }
  async finish(): Promise<void> {
    this.finished = true;
  }
  async cancel(): Promise<void> {}
}

const dirs: string[] = [];
function tempDir(): string {
  const d = mkdtempSync(join(tmpdir(), "gj-video-"));
  dirs.push(d);
  return d;
}
afterEach(() => {
  for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true });
});

describe("VideoRecorder", () => {
  it("times frames from the first one, lasts each until the next, and logs the first frame's clock time", async () => {
    const writer = new FakeWriter();
    const log: FlightEventInput[] = [];
    const rec = new VideoRecorder({ path: "x.mp4", log: (e) => log.push(e), makeWriter: () => writer });
    const aus = clipFrames().slice(0, 3);
    const times = [10_000, 10_040, 10_070];
    aus.forEach((au, i) => rec.add({ au, atMs: times[i]! }));
    await rec.finish();
    expect(writer.frames.map((f) => f.timestampS)).toEqual([0, 0.04, 0.07]);
    expect(writer.frames.map((f) => Math.round(f.durationS * 1000))).toEqual([40, 30, 33]);
    expect(writer.frames[0]!.key).toBe(true);
    expect(writer.finished).toBe(true);
    expect(log).toEqual([
      { type: "video-first-frame", epochMs: 10_000, file: "x.mp4", codec: expect.stringMatching(/^avc1\./), width: 960, height: 720 },
    ]);
    expect(rec.frames).toBe(3);
  });

  it("stops for good on a write error, logs it once, and never throws", async () => {
    const writer = new FakeWriter();
    writer.failAt = 1;
    const log: FlightEventInput[] = [];
    const rec = new VideoRecorder({ path: "x.mp4", log: (e) => log.push(e), makeWriter: () => writer });
    clipFrames().forEach((au, i) => rec.add({ au, atMs: i * 33 }));
    await rec.finish();
    expect(writer.frames).toHaveLength(1);
    expect(rec.error).toBe("disk full");
    expect(log.filter((e) => e.type === "error")).toEqual([{ type: "error", message: "Video recording stopped: disk full" }]);
    expect(writer.finished).toBe(false);
  });

  it("refuses a first frame with no SPS without throwing", async () => {
    const log: FlightEventInput[] = [];
    const rec = new VideoRecorder({ path: "x.mp4", log: (e) => log.push(e), makeWriter: () => new FakeWriter() });
    const delta = clipFrames()[1]!;
    rec.add({ au: delta, atMs: 0 });
    await rec.finish();
    expect(rec.error).toMatch(/no SPS/);
  });
});

describe("Mp4Writer", () => {
  it("writes an MP4 that reads back with every frame at its time", async () => {
    const path = join(tempDir(), "flight.mp4");
    const rec = new VideoRecorder({ path, log: () => {} });
    const frames = clipFrames();
    frames.forEach((au, i) => rec.add({ au, atMs: 1_000 + i * 33 + (i % 3) }));
    await rec.finish();
    expect(rec.error).toBeNull();

    const input = new Input({ source: new FilePathSource(path), formats: ALL_FORMATS });
    const track = await input.getPrimaryVideoTrack();
    expect(track).not.toBeNull();
    expect([track!.codedWidth, track!.codedHeight]).toEqual([960, 720]);
    const sink = new EncodedPacketSink(track!);
    const got: number[] = [];
    for await (const p of sink.packets()) got.push(Math.round(p.timestamp * 1000));
    input.dispose();
    expect(got).toEqual(frames.map((_, i) => i * 33 + (i % 3)));
  });
});

describe("VideoRelay", () => {
  it("sends each datagram unchanged to 127.0.0.1 on its port", async () => {
    const sock = dgram.createSocket("udp4");
    await new Promise<void>((r) => sock.bind(0, "127.0.0.1", () => r()));
    const got: Buffer[] = [];
    sock.on("message", (m) => got.push(m));
    const relay = new VideoRelay(sock.address().port);
    relay.send(new Uint8Array([0, 0, 0, 1, 0x67, 1, 2, 3]));
    await vi.waitFor(() => expect(got).toHaveLength(1));
    expect([...got[0]!]).toEqual([0, 0, 0, 1, 0x67, 1, 2, 3]);
    await relay.close();
    sock.close();
    expect(relay.sent).toBe(1);
  });

  it("does not throw when nobody listens on the port", async () => {
    const relay = new VideoRelay(65_000);
    relay.send(new Uint8Array([1, 2, 3]));
    await relay.close();
    await relay.close();
  });
});

describe("VideoPipeline", () => {
  /** A transport that only delivers what the test pushes on the video port. */
  function fakeTransport() {
    let handler: ((d: Uint8Array) => void) | null = null;
    const t: UdpTransport = {
      send: async () => {},
      onMessage: (_port, h) => {
        handler = h;
        return () => {
          handler = null;
        };
      },
      close: async () => {},
    };
    return { t, push: (d: Uint8Array) => handler?.(d), listening: () => handler !== null };
  }

  it("relays every datagram, records the frames, and logs start and stop", async () => {
    const sock = dgram.createSocket("udp4");
    await new Promise<void>((r) => sock.bind(0, "127.0.0.1", () => r()));
    sock.setRecvBufferSize(4 * 1024 * 1024); // the test sends the whole clip at once
    let relayed = 0;
    sock.on("message", () => relayed++);
    const ft = fakeTransport();
    const writer = new FakeWriter();
    const log: FlightEventInput[] = [];
    let now = 0;
    const p = new VideoPipeline({
      transport: ft.t,
      videoPort: 11111,
      relayPort: sock.address().port,
      mp4Path: "x.mp4",
      log: (e) => log.push(e),
      now: () => now,
      makeWriter: () => writer,
    });
    const frames = clipFrames();
    let datagrams = 0;
    for (const au of frames) {
      for (let i = 0; i < au.data.length; i += 1460) {
        ft.push(au.data.subarray(i, i + 1460));
        datagrams++;
        now += 1;
      }
      now += 30;
    }
    await vi.waitFor(() => expect(relayed).toBe(datagrams));
    const stats = await p.stop();
    sock.close();
    expect(ft.listening()).toBe(false);
    expect(stats).toMatchObject({ frames: 90, skipped: 0, relayed: datagrams, relayErrors: 0, recordError: null });
    expect(writer.frames).toHaveLength(90);
    expect(log[0]).toEqual({ type: "video-start", relayPort: expect.any(Number), file: "x.mp4" });
    expect(log.at(-1)).toMatchObject({ type: "video-stop", frames: 90 });
    expect(await p.stop()).toEqual(stats);
  });
});
