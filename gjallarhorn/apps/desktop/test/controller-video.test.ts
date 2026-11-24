/// <reference types="node" />
import { afterEach, describe, expect, it, vi } from "vitest";
import dgram from "node:dgram";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { startFakeTello, type FakeTello } from "@gjallarhorn/fake-tello";
import { createNodeUdpTransport } from "@gjallarhorn/transport-node";
import { FlightController } from "../src/main/controller";
import { mp4PathFor } from "../src/main/controller-video";
import { FlightRecorder } from "../src/main/flight-recorder";
import { VideoPipeline } from "../src/main/video-pipeline";

const STATE_PORT = 18960;
const VIDEO_PORT = 18961;
const CLIP = fileURLToPath(new URL("../../../fixtures/synthetic/testsrc-960x720-3s.h264", import.meta.url));

let fake: FakeTello;
let ctl: FlightController;
let relaySock: dgram.Socket;
let relayed = 0;
let dir: string;
let recorder: FlightRecorder;

async function setup(withVideo = true) {
  dir = mkdtempSync(join(tmpdir(), "gj-ctl-video-"));
  recorder = new FlightRecorder({ dir });
  relaySock = dgram.createSocket("udp4");
  await new Promise<void>((r) => relaySock.bind(0, "127.0.0.1", () => r()));
  relaySock.setRecvBufferSize(4 * 1024 * 1024);
  relayed = 0;
  relaySock.on("message", () => relayed++);
  fake = await startFakeTello({
    host: "127.0.0.1",
    commandPort: 0,
    stateSendPort: STATE_PORT,
    videoFile: CLIP,
    videoSendPort: VIDEO_PORT,
  });
  const endpoint = { droneIp: "127.0.0.1", commandPort: fake.port, localCommandPort: 0, statePort: STATE_PORT };
  ctl = new FlightController(
    {
      endpoints: { pretend: { mode: "pretend", ...endpoint }, real: { mode: "real", ...endpoint } },
      initialMode: "pretend",
      recorder,
      createTransport: (t) =>
        createNodeUdpTransport({
          droneIp: "127.0.0.1",
          commandPort: t.commandPort,
          statePort: STATE_PORT,
          videoPort: VIDEO_PORT,
          bindAddress: "127.0.0.1",
        }),
      videoPort: VIDEO_PORT,
      relayPort: relaySock.address().port,
      startVideo: withVideo ? (o) => new VideoPipeline(o) : undefined,
    },
    () => {},
  );
}

afterEach(async () => {
  if (!ctl) return; // a test that needed no drone
  await ctl.close();
  await fake.close();
  relaySock.close();
  rmSync(dir, { recursive: true, force: true });
  ctl = undefined as unknown as FlightController;
});

function logLines(path: string): Array<{ type: string; [k: string]: unknown }> {
  return readFileSync(path, "utf8")
    .trim()
    .split("\n")
    .map((l) => JSON.parse(l));
}

/** Connect does switch the video on by itself now; wait until that first start has finished. */
async function waitForAutoVideo() {
  await vi.waitFor(() => expect(ctl.snapshot().videoOn).toBe(true), { timeout: 5000 });
}

describe("FlightController video", () => {
  it("names the MP4 after the flight log", () => {
    expect(mp4PathFor("C:/logs/flight-20261115-101500.jsonl")).toBe("C:/logs/flight-20261115-101500.mp4");
    expect(mp4PathFor(null)).toBeNull();
    expect(mp4PathFor("C:/logs/flight-20261115-101500.jsonl", 2)).toBe("C:/logs/flight-20261115-101500-2.mp4");
  });

  it("is refused before connecting", async () => {
    await setup();
    expect(await ctl.startVideo()).toEqual({ ok: false, message: "Connect first" });
    expect(ctl.snapshot().videoOn).toBe(false);
  });

  it("is refused when the app gave no video pipeline", async () => {
    await setup(false);
    expect((await ctl.connect()).ok).toBe(true);
    expect(await ctl.startVideo()).toEqual({ ok: false, message: "Video is not available in this build" });
  });

  it("sends streamon, relays the video, and records an MP4 next to the flight log", async () => {
    await setup();
    expect((await ctl.connect()).ok).toBe(true);
    const logPath = recorder.path!;
    await waitForAutoVideo(); // the first start is the automatic one after Connect
    expect(ctl.snapshot().videoOn).toBe(true);
    await vi.waitFor(() => expect(relayed).toBeGreaterThan(100), { timeout: 5000 });
    expect(await ctl.stopVideo()).toEqual({ ok: true });
    expect(ctl.snapshot().videoOn).toBe(false);
    const mp4 = mp4PathFor(logPath)!;
    expect(existsSync(mp4)).toBe(true);
    const lines = logLines(logPath);
    expect(lines.some((l) => l.type === "send" && l.text === "streamon")).toBe(true);
    expect(lines.find((l) => l.type === "video-start")).toMatchObject({ file: mp4 });
    expect(lines.find((l) => l.type === "video-first-frame")).toMatchObject({ width: 960, height: 720 });
    const stop = lines.find((l) => l.type === "video-stop")!;
    expect(stop.frames as number).toBeGreaterThan(0);
    expect(stop.recordError).toBeNull();
    expect(lines.some((l) => l.type === "send" && l.text === "streamoff")).toBe(true);
  });

});

describe("FlightController video across presses and disconnects", () => {
  it("gives a second Video press in the same flight its own MP4, so the first is kept", async () => {
    await setup();
    expect((await ctl.connect()).ok).toBe(true);
    const logPath = recorder.path!;
    await waitForAutoVideo();
    await vi.waitFor(() => expect(relayed).toBeGreaterThan(30), { timeout: 5000 });
    expect((await ctl.stopVideo()).ok).toBe(true);
    const seen = relayed;
    expect((await ctl.startVideo()).ok).toBe(true);
    await vi.waitFor(() => expect(relayed).toBeGreaterThan(seen + 30), { timeout: 5000 });
    expect((await ctl.stopVideo()).ok).toBe(true);
    const starts = logLines(logPath).filter((l) => l.type === "video-start");
    expect(starts.map((l) => l.file)).toEqual([mp4PathFor(logPath), mp4PathFor(logPath, 2)]);
    expect(starts[0]!.file).not.toBe(starts[1]!.file);
    expect(existsSync(mp4PathFor(logPath)!)).toBe(true);
    expect(existsSync(mp4PathFor(logPath, 2)!)).toBe(true);
  });

  it("stops the video and finishes the MP4 on disconnect", async () => {
    await setup();
    expect((await ctl.connect()).ok).toBe(true);
    const logPath = recorder.path!;
    await waitForAutoVideo();
    await vi.waitFor(() => expect(relayed).toBeGreaterThan(50), { timeout: 5000 });
    expect((await ctl.disconnect()).ok).toBe(true);
    expect(ctl.snapshot().videoOn).toBe(false);
    expect(logLines(logPath).some((l) => l.type === "video-stop")).toBe(true);
  });
});

describe("FlightController automatic video after Connect", () => {
  it("starts video once by itself after a connect that worked, and records it as automatic", async () => {
    await setup();
    const spy = vi.spyOn(ctl, "startVideo");
    expect((await ctl.connect()).ok).toBe(true);
    const logPath = recorder.path!;
    await vi.waitFor(() => expect(ctl.snapshot().videoOn).toBe(true), { timeout: 5000 });
    expect(spy).toHaveBeenCalledTimes(1);
    expect(ctl.snapshot().log.some((l) => l.text === "Video on: automatic")).toBe(true);
    expect(logLines(logPath).some((l) => l.type === "ui" && l.action === "video-on" && l.source === "app")).toBe(true);
  });

  it("retries a failed first streamon once after 2 s, and not a third time", async () => {
    await setup();
    vi.useFakeTimers({ toFake: ["setTimeout"] });
    try {
      const spy = vi.spyOn(ctl, "startVideo").mockResolvedValue({ ok: false, message: "timeout" });
      expect((await ctl.connect()).ok).toBe(true);
      expect(spy).toHaveBeenCalledTimes(1);
      await vi.advanceTimersByTimeAsync(1999);
      expect(spy).toHaveBeenCalledTimes(1);
      await vi.advanceTimersByTimeAsync(1);
      expect(spy).toHaveBeenCalledTimes(2);
      await vi.advanceTimersByTimeAsync(10000);
      expect(spy).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not retry when the session is gone by then", async () => {
    await setup();
    vi.useFakeTimers({ toFake: ["setTimeout"] });
    try {
      const spy = vi.spyOn(ctl, "startVideo").mockResolvedValue({ ok: false, message: "timeout" });
      expect((await ctl.connect()).ok).toBe(true);
      expect(spy).toHaveBeenCalledTimes(1);
      expect((await ctl.disconnect()).ok).toBe(true);
      await vi.advanceTimersByTimeAsync(10000);
      expect(spy).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("FlightController video snapshot fields", () => {
  it("sets videoRecording and videoSinceMs on video start and clears them on stop", async () => {
    await setup();
    expect(ctl.snapshot()).toMatchObject({ videoRecording: false, videoSinceMs: null });
    const before = Date.now();
    expect((await ctl.connect()).ok).toBe(true);
    await waitForAutoVideo();
    const on = ctl.snapshot();
    expect(on.videoRecording).toBe(true);
    expect(on.videoSinceMs).toBeGreaterThanOrEqual(before);
    expect((await ctl.stopVideo()).ok).toBe(true);
    expect(ctl.snapshot()).toMatchObject({ videoOn: false, videoRecording: false, videoSinceMs: null });
  });
});
