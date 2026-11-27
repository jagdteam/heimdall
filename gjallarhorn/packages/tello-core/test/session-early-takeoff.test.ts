import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { read } from "../src/commands";
import { TELLO_DEFAULTS } from "../src/defaults";
import { TelloSession } from "../src/session";
import { FakeTransport } from "./fake-transport";
import { CMD, STATE, makeHelpers } from "./session-helpers";

let t: FakeTransport;
let s: TelloSession;

beforeEach(() => {
  vi.useFakeTimers();
  t = new FakeTransport();
  s = new TelloSession(t);
});

afterEach(async () => {
  await s.close();
  vi.useRealTimers();
});

const { cmdTexts, toSdk } = makeHelpers(() => t, () => s);

// Flight 2026-11-23 15:08: [ms after the takeoff send, tof in cm]; straight lines in between.
const FLIGHT: [number, number][] = [
  [0, 10], [900, 10], [1000, 20], [1300, 45], [1600, 69], [1900, 86], [2300, 99], [2600, 101], [3000, 102],
  [3500, 94], [4000, 85], [4500, 78], [5000, 73], [5500, 72], [6500, 76], [8000, 74],
];

/** The tof of the recorded flight at ms after the send. */
function tofAt(ms: number): number {
  for (let i = 1; i < FLIGHT.length; i++) {
    const [t1, v1] = FLIGHT[i]!;
    const [t0, v0] = FLIGHT[i - 1]!;
    if (ms <= t1) return Math.round(v0 + ((v1 - v0) * (ms - t0)) / (t1 - t0));
  }
  return 74;
}

/** One state packet with the given tof (h in 10 cm steps). */
const stTof = (tof: number) => t.emit(STATE, `h:${Math.floor(tof / 10) * 10};tof:${tof};bat:87;`);

/** Send state at 10 Hz from `from` to `to` ms after the send; stop at the first ms where flying. Returns that ms or null. */
async function replay(from: number, to: number, tof: (ms: number) => number = tofAt): Promise<number | null> {
  for (let ms = from; ms <= to; ms += 100) {
    stTof(tof(ms));
    await vi.advanceTimersByTimeAsync(0);
    if (s.basePhase === "flying") return ms;
    await vi.advanceTimersByTimeAsync(100);
  }
  return null;
}

/** Send state at 10 Hz from `from` to `to` ms after the send, flying or not (the clock ends at `to` + 100). */
async function keep(from: number, to: number): Promise<void> {
  for (let ms = from; ms <= to; ms += 100) {
    stTof(tofAt(ms));
    await vi.advanceTimersByTimeAsync(100);
  }
}

/** Connect, start a takeoff (state fed from the send on), return its promise. */
async function startTakeoff() {
  await toSdk();
  return { tk: s.takeoff() };
}

describe("early takeoff release by settled height", () => {
  it("replays the recorded flight: flying near 5 s, not at the 2.6 to 3.0 s peak, not before the minimum", async () => {
    const { tk } = await startTakeoff();
    const at = await replay(0, 8000);
    expect(at).not.toBeNull();
    expect(at!).toBeGreaterThanOrEqual(TELLO_DEFAULTS.takeoffEarlyMinMs);
    expect(at!).toBeGreaterThan(3000); // after the 1 m peak (2.6 to 3.0 s)
    expect(at!).toBeLessThanOrEqual(5500);
    await expect(tk).resolves.toEqual({ ok: true, reply: "confirmed by state" });
    expect(cmdTexts()).toEqual(["command", "takeoff"]);
  });

  it("replays the 17:57 flight: released between 3.5 and 4.2 s, once the height is steady at 83 cm", async () => {
    const trace: [number, number][] = [
      [0, 10], [500, 10], [1000, 23], [1500, 58], [2000, 73], [2600, 78], [3100, 82], [3600, 83], [4100, 83],
      [4500, 83], [5000, 83],
    ];
    const tof = (ms: number): number => {
      for (let i = 1; i < trace.length; i++) {
        const [t1, v1] = trace[i]!;
        const [t0, v0] = trace[i - 1]!;
        if (ms <= t1) return Math.round(v0 + ((v1 - v0) * (ms - t0)) / (t1 - t0));
      }
      return 83;
    };
    const { tk } = await startTakeoff();
    const at = await replay(0, 5000, tof);
    expect(at).not.toBeNull();
    expect(at!).toBeGreaterThanOrEqual(3500);
    expect(at!).toBeLessThanOrEqual(4200);
    await expect(tk).resolves.toEqual({ ok: true, reply: "confirmed by state" });
  });

  it("a takeoff whose tof keeps changing still releases at 8 s", async () => {
    const { tk } = await startTakeoff();
    const wobble = (ms: number) => 70 + ((ms / 100) % 2 === 0 ? 0 : 12);
    const at = await replay(0, 9000, wobble);
    expect(at).toBe(8000);
    await expect(tk).resolves.toEqual({ ok: true, reply: "confirmed by state" });
  });

  /** Fly to the early hand-over, then keep state coming until 5900 ms; the clock ends at 6000. */
  async function handedOver(): Promise<void> {
    await startTakeoff();
    const at = (await replay(0, 8000))!;
    await keep(at + 100, 5900);
  }

  /** State at 10 Hz for ms with a fixed tof (h in 10 cm steps). */
  async function hold(ms: number, tof: number): Promise<void> {
    for (let i = 0; i < ms / 100; i++) {
      stTof(tof);
      await vi.advanceTimersByTimeAsync(100);
    }
  }

  const lands = () => cmdTexts().filter((x) => x === "land").length;

  it("a land pressed right after the hand-over is sent at once", async () => {
    await handedOver();
    void s.land();
    await vi.advanceTimersByTimeAsync(0);
    expect(cmdTexts().at(-1)).toBe("land");
    expect(s.basePhase).toBe("landing");
    expect(s.landPending).toBe(false);
  });

  it("a silent Tello: land is resent after 1 s, then an ok lands", async () => {
    await handedOver();
    const ln = s.land();
    await hold(900, 74);
    expect(lands()).toBe(1);
    await hold(200, 74);
    expect(lands()).toBe(2);
    t.emit(CMD, "ok");
    await expect(ln).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
  });

  it("an error reply to land is resent after 1 s, then an ok lands", async () => {
    await handedOver();
    const ln = s.land();
    await vi.advanceTimersByTimeAsync(200);
    t.emit(CMD, "error");
    await hold(900, 74);
    expect(lands()).toBe(2);
    t.emit(CMD, "ok");
    await expect(ln).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
  });

  it("a silent Tello whose tof falls to the ground lands with no reply", async () => {
    await handedOver();
    const ln = s.land();
    await hold(500, 74);
    await hold(300, 40);
    expect(s.basePhase).toBe("landing");
    await hold(200, 12);
    await expect(ln).resolves.toEqual({ ok: true, reply: "confirmed by state" });
    expect(s.basePhase).toBe("sdk");
    expect(lands()).toBe(1);
  });

  it("a descending drone is not sent a second land", async () => {
    await handedOver();
    void s.land();
    await hold(500, 74);
    await hold(1500, 55);
    expect(lands()).toBe(1);
  });

  it("the late takeoff ok then land ok lands", async () => {
    await handedOver();
    const ln = s.land();
    await hold(300, 74);
    t.emit(CMD, "ok"); // the late takeoff ok: the wait is cleared, so it is not swallowed
    await expect(ln).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
    t.emit(CMD, "ok"); // nothing in flight: dropped
    await vi.advanceTimersByTimeAsync(0);
    expect(s.basePhase).toBe("sdk");
  });

  it("emergency during the resend loop stops it and sends nothing more", async () => {
    await handedOver();
    const ln = s.land();
    await hold(1100, 74);
    expect(lands()).toBe(2);
    const em = s.emergency();
    await vi.advanceTimersByTimeAsync(0);
    expect(cmdTexts().at(-1)).toBe("emergency");
    t.emit(CMD, "ok");
    await expect(em).resolves.toMatchObject({ ok: true });
    await expect(ln).resolves.toMatchObject({ ok: false, reason: "cancelled" });
    await hold(3000, 74);
    expect(lands()).toBe(2);
    expect(s.basePhase).toBe("sdk");
  });

  it("a land that never gets a reply stops resending at takeoffReplyWaitMs, then waits out its own timeout", async () => {
    await handedOver();
    const ln = s.land();
    await hold(TELLO_DEFAULTS.takeoffReplyWaitMs, 74);
    const sent = cmdTexts().filter((c) => c === "land").length;
    let done = false;
    void ln.then(() => (done = true));
    await hold(1000, 74);
    expect(done).toBe(false); // the last land is not cancelled at the deadline
    expect(cmdTexts().filter((c) => c === "land").length).toBe(sent); // and no more resends
    await hold(TELLO_DEFAULTS.takeoffLandTimeoutMs, 74);
    const r = await ln;
    expect(r.ok).toBe(false);
    expect(s.basePhase).toBe("flying");
  });

  it("the late ok does not complete a command sent after the release", async () => {
    await startTakeoff();
    const at = (await replay(0, 8000))!;
    await keep(at + 100, 5900);
    const bat = s.run(read("battery?"));
    await vi.advanceTimersByTimeAsync(200);
    expect(cmdTexts().at(-1)).toBe("battery?");
    let done = false;
    void bat.then(() => (done = true));
    t.emit(CMD, "ok"); // late takeoff ok
    await vi.advanceTimersByTimeAsync(0);
    expect(done).toBe(false);
    t.emit(CMD, "87");
    await expect(bat).resolves.toMatchObject({ ok: true, reply: "87" });
  });

  it("emergency at 6 s goes out at once and clears the pending reply", async () => {
    await startTakeoff();
    const at = (await replay(0, 8000))!;
    await keep(at + 100, 5900);
    void s.land();
    const em = s.emergency();
    await vi.advanceTimersByTimeAsync(0);
    expect(cmdTexts().at(-1)).toBe("emergency");
    t.emit(CMD, "ok");
    await expect(em).resolves.toMatchObject({ ok: true });
    expect(s.basePhase).toBe("sdk");
    // the land went out at once (Land is immediate once flying); the emergency cancelled it
    expect(cmdTexts().filter((x) => x === "land")).toHaveLength(1);
  });
});

describe("settle check needs fresh height and enough samples", () => {
  /** Emit state with the given tof at each ms after the send (clock moves between them); h as given. */
  async function feed(times: number[], tof: number, h: number): Promise<void> {
    let now = 0;
    for (const at of times) {
      await vi.advanceTimersByTimeAsync(at - now);
      now = at;
      t.emit(STATE, `h:${h};tof:${tof};bat:87;`);
      await vi.advanceTimersByTimeAsync(0);
    }
  }

  it("2 settled samples that span the window do not hand over", async () => {
    await startTakeoff();
    await feed([3600, 4300], 80, 80);
    expect(s.basePhase).toBe("takingoff");
  });

  it("4 settled samples with h above 0 hand over", async () => {
    const { tk } = await startTakeoff();
    await feed([3600, 3900, 4100, 4400], 80, 80);
    expect(s.basePhase).toBe("flying");
    await expect(tk).resolves.toEqual({ ok: true, reply: "confirmed by state" });
  });

  it("4 settled samples with h equal to 0 do not hand over", async () => {
    await startTakeoff();
    await feed([3600, 3900, 4100, 4400], 80, 0);
    expect(s.basePhase).toBe("takingoff");
  });
});
