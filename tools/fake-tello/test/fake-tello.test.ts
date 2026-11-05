import { describe, it, expect, afterEach } from "vitest";
import dgram from "node:dgram";
import { startFakeTello, type FakeTello } from "../src/index";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

function bind(): Promise<dgram.Socket> {
  return new Promise((resolve) => {
    const s = dgram.createSocket("udp4");
    s.bind(0, "127.0.0.1", () => resolve(s));
  });
}

class Client {
  replies: string[] = [];
  states: string[] = [];
  constructor(readonly cmd: dgram.Socket, readonly state: dgram.Socket, readonly fake: FakeTello) {
    cmd.on("message", (m) => this.replies.push(m.toString("ascii")));
    state.on("message", (m) => this.states.push(m.toString("ascii")));
  }
  send(text: string) {
    this.cmd.send(text, this.fake.port, "127.0.0.1");
  }
  async waitReplies(n: number, ms = 1000) {
    const end = Date.now() + ms;
    while (this.replies.length < n && Date.now() < end) await wait(5);
    return this.replies;
  }
  async close() {
    await new Promise<void>((r) => this.cmd.close(() => r()));
    await new Promise<void>((r) => this.state.close(() => r()));
  }
}

describe("fake-tello", () => {
  let fake: FakeTello;
  let c: Client;
  const delays = { takeoffDelayMs: 60, landDelayMs: 60, moveDelayMs: 30, stateIntervalMs: 20 };
  async function setup() {
    const state = await bind();
    const cmd = await bind();
    fake = await startFakeTello({ commandPort: 0, stateTargetPort: state.address().port, ...delays });
    c = new Client(cmd, state, fake);
  }
  afterEach(async () => {
    await fake.close();
    await c.close();
  });

  it("command -> ok and state starts", async () => {
    await setup();
    c.send("command");
    expect(await c.waitReplies(1)).toEqual(["ok"]);
    await wait(100);
    expect(c.states.length).toBeGreaterThan(0);
    expect(c.states[0]).toBe(
      "pitch:0;roll:0;yaw:0;vgx:0;vgy:0;vgz:0;templ:83;temph:85;tof:10;h:0;bat:87;baro:-60.08;time:0;agx:0.00;agy:0.00;agz:-1000.00;\r\n",
    );
  });

  it("errors before SDK mode and sends no state", async () => {
    await setup();
    c.send("takeoff");
    expect(await c.waitReplies(1)).toEqual(["error"]);
    await wait(80);
    expect(c.states).toEqual([]);
    expect(fake.received).toEqual(["takeoff"]);
  });

  it("takeoff and land reply ok and change h in state", async () => {
    await setup();
    c.send("command");
    await c.waitReplies(1);
    c.send("takeoff");
    await c.waitReplies(2);
    expect(c.replies).toEqual(["ok", "ok"]);
    expect(fake.flying).toBe(true);
    await wait(60);
    expect(c.states.at(-1)).toContain("h:80;");
    expect(c.states.at(-1)).toContain("tof:90;");
    c.send("land");
    await c.waitReplies(3);
    expect(fake.flying).toBe(false);
    await wait(60);
    expect(c.states.at(-1)).toContain("h:0;");
  });

  it("emergency cancels a pending land", async () => {
    await setup();
    c.send("command");
    await c.waitReplies(1);
    c.send("takeoff");
    await c.waitReplies(2);
    c.send("land");
    await wait(10);
    c.send("emergency");
    await c.waitReplies(3);
    expect(c.replies).toEqual(["ok", "ok", "ok"]);
    expect(fake.flying).toBe(false);
    await wait(120);
    expect(c.replies).toHaveLength(3); // the land reply never came
  });

  it("busy rejects other commands", async () => {
    await setup();
    c.send("command");
    await c.waitReplies(1);
    c.send("takeoff");
    await wait(10);
    c.send("battery?");
    await c.waitReplies(2);
    expect(c.replies[1]).toBe("error");
    await c.waitReplies(3);
    expect(c.replies[2]).toBe("ok");
  });

  it("moves need flight; battery and other queries answer", async () => {
    await setup();
    c.send("command");
    c.send("up 20");
    await c.waitReplies(2);
    expect(c.replies).toEqual(["ok", "error"]);
    c.send("battery?");
    await c.waitReplies(3);
    expect(c.replies[2]).toBe("87");
    c.send("speed?");
    await c.waitReplies(4);
    expect(c.replies[3]).toBe("0");
  });

  it("counts rc with no reply and keeps it out of received", async () => {
    await setup();
    c.send("command");
    await c.waitReplies(1);
    c.send("rc 0 0 0 0");
    c.send("rc 10 0 0 0");
    await wait(80);
    expect(fake.rcCount).toBe(2);
    expect(c.replies).toEqual(["ok"]);
    expect(fake.received).toEqual(["command"]);
  });

  it("setStateEnabled(false) stops state", async () => {
    await setup();
    c.send("command");
    await c.waitReplies(1);
    await wait(80);
    fake.setStateEnabled(false);
    await wait(40);
    const n = c.states.length;
    await wait(120);
    expect(c.states.length).toBe(n);
    fake.setStateEnabled(true);
    await wait(80);
    expect(c.states.length).toBeGreaterThan(n);
  });
});
