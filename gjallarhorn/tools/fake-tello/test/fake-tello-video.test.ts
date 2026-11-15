import { describe, it, expect, afterEach } from "vitest";
import dgram from "node:dgram";
import { fileURLToPath } from "node:url";
import { startFakeTello, type FakeTello } from "../src/index";
import { bind, wait } from "./udp-helpers";

describe("fake-tello video", () => {
  const clipPath = fileURLToPath(
    new URL("../../../fixtures/synthetic/testsrc-960x720-3s.h264", import.meta.url),
  );
  let fake: FakeTello;
  let cmd: dgram.Socket;
  let video: dgram.Socket;
  let packets: Buffer[];
  const replies: string[] = [];

  async function setup() {
    video = await bind();
    cmd = await bind();
    packets = [];
    replies.length = 0;
    video.on("message", (m) => packets.push(m));
    cmd.on("message", (m) => replies.push(m.toString("ascii")));
    fake = await startFakeTello({
      commandPort: 0,
      stateSendPort: video.address().port + 1,
      stateIntervalMs: 1000,
      videoFile: clipPath,
      videoSendPort: video.address().port,
      videoFps: 60,
    });
  }
  const send = (t: string) => cmd.send(t, fake.port, "127.0.0.1");
  async function until(cond: () => boolean, ms = 1000) {
    const end = Date.now() + ms;
    while (!cond() && Date.now() < end) await wait(5);
  }

  afterEach(async () => {
    await fake.close();
    await new Promise<void>((r) => cmd.close(() => r()));
    await new Promise<void>((r) => video.close(() => r()));
  });

  it("sends no video before streamon", async () => {
    await setup();
    send("command");
    await until(() => replies.length >= 1);
    await wait(150);
    expect(packets.length).toBe(0);
  });

  it("streams Annex-B datagrams of at most 1460 bytes after streamon", async () => {
    await setup();
    send("command");
    await until(() => replies.length >= 1);
    send("streamon");
    await until(() => packets.length >= 5);
    expect(replies).toEqual(["ok", "ok"]);
    expect(packets.length).toBeGreaterThanOrEqual(5);
    const first = packets[0]!;
    const startsWithCode =
      (first[0] === 0 && first[1] === 0 && first[2] === 1) ||
      (first[0] === 0 && first[1] === 0 && first[2] === 0 && first[3] === 1);
    expect(startsWithCode).toBe(true);
    for (const p of packets) expect(p.length).toBeLessThanOrEqual(1460);
  });

  it("stops after streamoff", async () => {
    await setup();
    send("command");
    await until(() => replies.length >= 1);
    send("streamon");
    await until(() => packets.length >= 3);
    send("streamoff");
    await until(() => replies.length >= 3);
    await wait(60);
    const n = packets.length;
    await wait(200);
    expect(packets.length).toBe(n);
  });
});
