import { vi } from "vitest";
import type { TelloSession } from "../src/session";
import type { FakeTransport } from "./fake-transport";

/** UDP port the session sends commands to and gets replies on. */
export const CMD = 8889;
/** UDP port the fake drone sends state packets to. */
export const STATE = 8890;
/** Let queued promise work and zero-delay timers run. */
export const flush = () => vi.advanceTimersByTimeAsync(0);

/**
 * Build the shared session test helpers. The transport and session are passed as getters
 * because each test file creates fresh ones in its own beforeEach.
 */
export function makeHelpers(t: () => FakeTransport, s: () => TelloSession) {
  /** Texts of every command sent so far, rc frames left out. */
  const cmdTexts = () => t().sent.filter((d) => !d.text.startsWith("rc ")).map((d) => d.text);
  /** How many rc frames were sent so far. */
  const rcCount = () => t().sent.filter((d) => d.text.startsWith("rc ")).length;
  /** Deliver a state packet with the given height. */
  const st = (h: number) => t().emit(STATE, `h:${h};bat:87;`);
  /** Wait out the command gap, then deliver a reply. */
  const answer = async (text: string) => {
    await vi.advanceTimersByTimeAsync(100);
    t().emit(CMD, text);
  };
  /** Connect and get to the sdk phase. */
  const toSdk = async () => {
    const p = s().connect();
    await flush();
    st(0);
    t().emit(CMD, "ok");
    await p;
  };
  /** Connect, then take off with the given height and get to flying. */
  const toFlying = async (h = 50) => {
    await toSdk();
    st(h);
    const p = s().takeoff();
    await answer("ok");
    await p;
  };
  /** Take off from a session that is already in sdk and get to flying. */
  const toFlyingFromSdk = async () => {
    st(50);
    const p = s().takeoff();
    await answer("ok");
    await p;
  };
  /** The result a refused call returns in the given phase. */
  const invalid = (phase: string) => ({ ok: false, reason: "error", reply: `invalid phase: ${phase}` });
  /** Keep the link fresh with state packets (h) every 100 ms for ms. */
  const feed = async (ms: number, h: number) => {
    for (let i = 0; i < ms / 100; i++) {
      st(h);
      await vi.advanceTimersByTimeAsync(100);
    }
  };
  return { feed, cmdTexts, rcCount, st, answer, toSdk, toFlying, toFlyingFromSdk, invalid };
}
