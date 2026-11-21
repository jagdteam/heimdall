import { describe, it, expect, afterEach } from "vitest";
import dgram from "node:dgram";
import { startFakeTello, type FakeTello } from "../src/index";
import { bind, wait } from "./udp-helpers";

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

let fake: FakeTello;

let c: Client;

const delays = { takeoffDelayMs: 60, landDelayMs: 60, moveDelayMs: 30, stateIntervalMs: 20 };

async function setup(extra: { realBusy?: boolean; emergencyReply?: boolean } = {}) {
  const state = await bind();
  const cmd = await bind();
  fake = await startFakeTello({ commandPort: 0, stateSendPort: state.address().port, ...delays, ...extra });
  c = new Client(cmd, state, fake);
}

afterEach(async () => {
  await fake.close();
  await c.close();
});

describe("fake-tello (part 1)", () => {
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
});

describe("fake-tello (part 2)", () => {
  it("emergency cancels a pending land", async () => {
    await setup({ emergencyReply: true });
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

  it("realBusy false: busy rejects other commands with error", async () => {
    await setup({ realBusy: false });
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
});

describe("fake-tello (part 3)", () => {
  it("realBusy (default): commands during takeoff get no reply, land is dropped, takeoff ok is withheld", async () => {
    await setup();
    c.send("command");
    await c.waitReplies(1);
    c.send("takeoff");
    await wait(10);
    c.send("battery?");
    c.send("land");
    await wait(200);
    expect(c.replies).toEqual(["ok"]);
    expect(fake.received).toEqual(["command", "takeoff", "battery?", "land"]);
    expect(fake.flying).toBe(true);
    c.send("battery?");
    await c.waitReplies(2);
    expect(c.replies).toEqual(["ok", "87"]);
  });

  it("realBusy (default): a takeoff nobody disturbs still answers ok, and a land afterwards works", async () => {
    await setup();
    c.send("command");
    await c.waitReplies(1);
    c.send("takeoff");
    await c.waitReplies(2);
    expect(c.replies).toEqual(["ok", "ok"]);
    c.send("land");
    await c.waitReplies(3);
    expect(c.replies[2]).toBe("ok");
    expect(fake.flying).toBe(false);
  });

  it("realBusy (default): emergency during takeoff is answered and ends the takeoff", async () => {
    await setup({ emergencyReply: true });
    c.send("command");
    await c.waitReplies(1);
    c.send("takeoff");
    await wait(10);
    c.send("emergency");
    await c.waitReplies(2);
    expect(c.replies).toEqual(["ok", "ok"]);
    await wait(120);
    expect(c.replies).toHaveLength(2);
    expect(fake.flying).toBe(false);
  });
});

describe("fake-tello (part 4)", () => {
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

describe("fake-tello (part 5)", () => {
  it("emergency sends no reply by default but stops the motors: time freezes, tof 10", async () => {
    await setup();
    c.send("command");
    await c.waitReplies(1);
    c.send("takeoff");
    await c.waitReplies(2);
    c.send("emergency");
    await wait(100);
    expect(c.replies).toEqual(["ok", "ok"]);
    expect(fake.flying).toBe(false);
    expect(c.states.at(-1)).toContain("tof:10;");
    const frozen = fake.motorSeconds;
    await wait(1100);
    expect(fake.motorSeconds).toBe(frozen);
    expect(c.states.at(-1)).toContain(`time:${frozen};`);
  });

  it("state time counts motor-on seconds while the motors run", async () => {
    await setup();
    c.send("command");
    await c.waitReplies(1);
    expect(c.states.at(-1) ?? "").not.toContain("time:1;");
    c.send("takeoff");
    await c.waitReplies(2);
    await wait(1100);
    expect(fake.motorSeconds).toBeGreaterThanOrEqual(1);
    expect(c.states.at(-1)).toContain(`time:${fake.motorSeconds};`);
  });
});

describe("fake-tello (part 6)", () => {
  it("crash() stops the motors, tof 10, and answers nothing pending", async () => {
    await setup();
    c.send("command");
    await c.waitReplies(1);
    c.send("takeoff");
    await c.waitReplies(2);
    c.send("land");
    await wait(10);
    fake.crash();
    await wait(150);
    expect(c.replies).toEqual(["ok", "ok"]);
    expect(fake.flying).toBe(false);
    expect(c.states.at(-1)).toContain("tof:10;");
    const frozen = fake.motorSeconds;
    await wait(1100);
    expect(fake.motorSeconds).toBe(frozen);
  });
});
